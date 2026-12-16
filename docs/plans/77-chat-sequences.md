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

## 12. Working spec — A2: context lock-on-read, budget guidance, session naming, async runner (2026-12-15, branch `slice/context-lock-naming`, base main `65ea3fb`)

> **Status: WORKING SPEC — DRAFT pending human freeze.** Coordinator-
> relayed human authorization for this slice exists (brief recorded in
> the gauntlet handoff); the human model below is decided, not
> re-asked. This §12 is the frozen-substance half: acceptance ids
> A2-01…A2-23, decisions (a)–(i). Gherkin-shaped deltas live ONLY in
> this section/report — `features/**` zero-diff; no delta is proposed
> as already approved. Delivery appends the Plan 79 ASM-6 correction
> and the §12.9b outcome at implementation time (§12.9). English
> throughout; Portuguese only in the verbatim context line, the
> "Nova conversa" fallback, and the fictional-product regex.

### 12.1 Human model (decided)

- One per-turn budget optimizes **one product task** (Plan 79).
- **GREEN (free):** resolve the exact `product_id` (`product_catalog`
  search/detail, zero spend, §12.2 asserts it stays free).
- **FORK:** user already set on a store **and** that store sells the
  product? **B:** exact + shipping only, **never aggregator**.
  **A (open):** aggregator first; exact per store **only if budget
  allows after reserving shipping (0.02/store) for finalists**.
- Converge → composed answer within cap → **D success** (a new
  `product_id` may be set in state anytime, same session — that is
  re-resolution, §12.2) / **C failure** (correction loop pre-BLUE or
  honest defeat; partial ranking labeled partial, never claimed
  full).
- **NEW SESSION** ("Nova conversa") is an intentional reset:
  lock+history cleared, user config survives (frozen ACC-012).

### 12.2 Lock-on-read — draft keys in `agent_state` (decision a, b)

Storage keys are explicit and distinct from the commit trio:

| key | meaning |
|---|---|
| `draft_product_id` | product resolved by the last successful detail read |
| `draft_store` | store arg of that read, or `None` |
| `draft_product_name` | seller `name` of that read, stripped, or `None` |

Rationale (the trap): `turn_runner._commits_from_agent_state` emits a
commit iff trio `locked_store` **and** `product_id` are non-null.
Draft keys can never masquerade as a trio commit — a detail read
must never produce `outcome.commits`.

Rules:

- **Lock only on detail-branch success.** Lock iff ALL hold: result
  is a dict; no `error`/`blocked` key; `draft_product_id` := the
  validated `product_id` **argument**; and either
  `prices_by_store` is a dict and (`store is None` or `store` in it),
  or (`store is None` and `prices_by_store` missing/non-dict and
  body `name` is a non-empty string). Store-filtered single-store
  success locks with `draft_store = store`.
- **No lock (draft unchanged — not cleared):** `not_found`,
  `store_not_found` (incl. empty-`prices_by_store` + store arg),
  `validation_error`, `catalog_unavailable`, `blocked: timeout`,
  `unexpected_status_*`, non-dict result, detail with store arg and
  non-dict `prices_by_store`, and **every search-branch result**
  (search alone never locks and never clears an existing draft).
- **Name:** `draft_product_name` := body `name` stripped if a
  non-empty string, else `None`. Absent/empty name never overwrites
  a session title with empty (§12.5).
- **Store:** detail **with** store arg on success → `draft_store`
  := that store; detail **without** → `draft_store := None`
  (cleared, not retained — an unfiltered re-read means any store).
- **Re-resolution replaces** all three draft keys wholesale on
  every new lock, anytime, no `clear_product_lock` needed first.
  The trio is not touched by reads.
- **`commit_order`** overwrites the trio exactly as today
  (ACC-010 intact) **and clears all three draft keys to `None`**
  (draft superseded by the commit — frozen choice, not retained).
- **`clear_product_lock`** clears draft keys **and** trio (ACC-011
  intact). It does **not** clear session `title` (§12.5).
- **State access:** the `product_catalog` wrapper writes via the
  strands state object like `commit_order` (`state.set(k, v)` when
  available, else mapping assignment). If the tool context carries
  no agent/state (existing bare test contexts), locking is skipped
  silently — result unchanged, never raises.
- **Free stays free:** no `executor.execute`, `product_catalog`
  remains absent from `TOOL_PRICES_USDC`, ledger untouched by reads.

### 12.3 Per-turn context line (decision c)

Assembly point: **`build_agent`** — the model must see it, and
`invocation_state` is invisible to the model (Plan 02), so neither
runner message prefix nor invocation state is acceptable. `build_agent`
receives the session record's own state dict, so the line reflects
the draft as of turn start (previous turn's draft); a draft created
in-turn is visible via the tool result and from the next turn.

- Present iff `draft_product_id` is a non-empty string at build time.
- Inserted as its own line **immediately before** the final
  Portuguese-only bullet of the built prompt, so the built prompt's
  last non-empty line remains `- Always answer the user in
  Portuguese, never in English.` (A1 law). `SYSTEM_PROMPT` itself
  is unchanged; the built prompt equals it byte-for-byte when no
  draft is present.
- Exact formats (verbatim PT, user-facing exception; name from
  `draft_product_name` stored at lock time):
  - id+name+store: `produto atual: <id> (<name>) — loja <store>`
  - id+name: `produto atual: <id> (<name>)`
  - id+store: `produto atual: <id> — loja <store>`
  - id only: `produto atual: <id>`
  No name → no parenthesized segment; no store → no `— loja …`
  segment. Never render `None`/empty segments.

### 12.4 Budget-allocation prompt guidance (decision g, Plan 79 ASM-6 corrected)

Prompt-only; backend cap/guard/`TOOL_PRICES_USDC` unchanged. Insert
two bullets in `SYSTEM_PROMPT` **before** the Portuguese-only law,
breaking no CAT-18 pin (whitespace-normalized substrings):

```text
- Spend the per-turn budget on one product task. If the user has
  already chosen a store that sells the product, use
  store_applicable_coupons for that store plus shipping_quotes
  only; never call aggregator_coupons on that path.
- If no store is chosen (or the chosen store does not sell the
  product), call aggregator_coupons first, reserve 0.02 USDC per
  finalist for shipping_quotes, and call store_applicable_coupons
  per store only if the remaining budget still covers that call
  plus the reserved shipping; present the composed answer within
  the cap and label any ranking with an unverified or blocked term
  as partial, never as full.
```

Pinned substrings (acceptance A2-09…A2-11): `never call
aggregator_coupons on that path`; `store_applicable_coupons for
that store plus shipping_quotes only`; `call aggregator_coupons
first`; `reserve 0.02 USDC per finalist for shipping_quotes`;
`label any ranking with an unverified or blocked term as partial,
never as full`. All existing CAT-18 pins and the PT-last-line pin
stay green untouched.

### 12.5 Session naming (decision d)

- `SessionRecord.title: str | None = None`, additive, schema-v1
  compatible: `_session_copy`, Dynamo create item, and `save()`
  UPDATE (`title = :title`) carry it; `_session_from_item` reads
  `.get("title")` (absent → `None`); `schema_version` stays
  `Decimal(1)`; version>1 gate unchanged. Absent-title readers
  (old items, old code) must tolerate it.
- **Single choke point — `save()` sync:** both session stores, on
  `save()`, set `record.title := agent_state["draft_product_name"]`
  iff that value is a non-empty stripped string; otherwise the
  existing `record.title` is left unchanged (never overwritten with
  empty/`None`). This lands both paths with no per-path code: sync
  (`_persist_session` → `save`, incl. reload-retry wholesale
  `agent_state` replace) and async (worker `_apply_to_session` →
  `save`). Title = product **name** on draft-lock detail success;
  re-lock replaces it; `commit_order` clearing the draft does not
  erase an already-promoted title.
- **Read precedence** in `_session_summary` and
  `GET /sessions/{id}`: stored title (non-empty after strip)
  **wins**; else derived `_session_title(history)` (Plan 69); else
  `"Nova conversa"`. Short-id/date fallback is **rejected** — it
  would break the Plan 69 pins in `test_session_reads.py`.
- **Lifecycle:** `clear_product_lock` does not clear `title` (a
  name is not a lock; re-lock replaces). New session → `title=None`
  → derived fallback.
- **Frontend:** no new surface. Existing list/restore already
  renders `truncateLabel(summary.title) || "Nova conversa"`
  (`App.tsx:179`); stored names flow through it unchanged. Coder
  adds/updates only a pin that a stored product-name title renders
  in the list; no other frontend change.

### 12.6 Async runner transport (decision e)

`benchmarks/chat_sequences.py` gains an async mode; sync default
is byte-identical behavior.

- **Enablement:** `--async` in `argv` (`main(argv=None)` reads
  `sys.argv[1:]`; explicit list overrides; unknown tokens ignored)
  **or** env `CHAT_SEQUENCES_ASYNC` truthy (`1`/`true`/`yes`,
  case-insensitive, stripped). Either enables; neither → sync.
- **Contract:** `post_chat_task(session_id, message)` →
  `POST /chat/tasks`, expects 202 `{task_id, session_id,
  status:"queued"}` (missing `task_id` → `ChatTransportError`);
  then poll `poll_chat_task(task_id)` → `GET /chat/tasks/{id}`
  until terminal. `HttpChatTransport` implements both alongside
  sync `post_chat`; `run_sequence`/`run_all` take an injectable
  `async_mode` + `sleep`/`clock`/interval/budget seam (production
  defaults are the coder's choice; the seam and error labels below
  are normative).
- **Terminal mapping:** `task_status=="completed"` → body
  `outcome` evaluated exactly like a sync body. `"failed"` →
  sequence FAIL with `error="task failed"` (no step evaluation).
  Exhaustion (budget/deadline spent while still queued/running/
  unknown status) → `error="task polling exhausted"`. Only
  `completed`/`failed` are terminal; any other/missing
  `task_status` keeps polling.
- **Errors:** HTTP/non-202 on post or poll → `ChatTransportError`,
  same labels as sync (`HTTP <status>`, class-name-only wrap);
  token/secret values never printed. Errors fail the sequence, not
  the run (exit-code contract §4 unchanged).
- `session_id` from the 202 body feeds the next turn via the
  existing `_next_session_id` fallback rule.

### 12.7 Fictional-product expectation (decision f)

Append `foi encontrado` as an alternative to `_NOT_FOUND_PATTERN`
(plain substring — it also covers `não foi encontrado`); keep every
existing alternative. Pins: `foi encontrado`, `não foi encontrado`,
and a full sentence (`"o produto não foi encontrado no catálogo"`)
all match case-insensitively; denial/`no-R$-amount` forbids on
sequence 5 unchanged.

### 12.8 Acceptance — A2-01…A2-23 (draft Gherkin deltas, §12 only)

| id | Given / When / Then (one line) |
|---|---|
| A2-01 | Given a detail success (200, `prices_by_store` dict), When the model calls `product_catalog(product_id)`, Then draft=`{id, None, name}` is set in agent state, trio untouched, `outcome.commits` empty, zero spend. |
| A2-02 | Given any no-lock payload (`not_found`/`store_not_found`/`validation_error`/`catalog_unavailable`/timeout/`unexpected_status_*`/non-dict/store+non-dict prices), When detail is called, Then the prior draft is unchanged. |
| A2-03 | Given an existing draft, When a search-branch call returns matches, Then no draft key changes (search neither locks nor clears). |
| A2-04 | Given draft=X, When a new detail success for Y arrives (no clear first), Then draft is wholly replaced by Y's id/store/name. |
| A2-05 | Given detail success with `store=s`, Then `draft_store=s`; Given detail success without store, Then `draft_store=None`. |
| A2-06 | Given detail success with absent/empty/non-string `name`, Then `draft_product_name=None` and the session title is not overwritten. |
| A2-07 | Given a draft+trio set, When `commit_order` runs, Then trio is overwritten (ACC-010) and draft keys are `None`; When `clear_product_lock` runs, Then draft+trio are `None` (ACC-011). |
| A2-08 | Given a locked draft, When a turn builds its prompt, Then exactly one of the four §12.3 line formats appears before the PT bullet; Given no draft, Then the built prompt equals `SYSTEM_PROMPT` byte-for-byte. |
| A2-09 | Given `SYSTEM_PROMPT`, Then it contains `never call aggregator_coupons on that path` and `store_applicable_coupons for that store plus shipping_quotes only`. |
| A2-10 | Given `SYSTEM_PROMPT`, Then it contains `call aggregator_coupons first` and `reserve 0.02 USDC per finalist for shipping_quotes`. |
| A2-11 | Given `SYSTEM_PROMPT`, Then it contains `label any ranking with an unverified or blocked term as partial, never as full`, every CAT-18 pin holds, the PT bullet is last, and backend cap/guard prices are unchanged. |
| A2-12 | Given a pre-A2 stored item (no `title`), When it is read, Then `title=None` and no schema error; create/copy/save round-trip `title` in-memory and Dynamo (v1). |
| A2-13 | Given a sync turn ending with a draft name, When the session is persisted, Then `GET /sessions` shows that product name as `title`. |
| A2-14 | Given an async task ending with a draft name, When the worker writes back, Then `GET /sessions` shows that product name as `title` (parity with A2-13). |
| A2-15 | Given stored title T and history-derived title H, When summaries/detail are read, Then `title=T`; Given no stored title, Then `title=H` (Plan 69 pins green). |
| A2-16 | Given title=T, When `clear_product_lock` runs, Then `title` remains T; Given a re-lock to name U, Then `title` becomes U on next save. |
| A2-17 | Given a new session, Then `title=None` → derived/`"Nova conversa"` fallback; frontend list renders the stored name via the existing label path. |
| A2-18 | Given `--async` argv or truthy `CHAT_SEQUENCES_ASYNC`, When `main()` runs, Then async transport is used; Given neither, Then sync `POST /chat` behavior is byte-identical. |
| A2-19 | Given fake polls queued→running→completed, When a 2-turn sequence runs async, Then the 202 `session_id` chains turns and the completed `outcome` is evaluated like sync. |
| A2-20 | Given a poll returning `task_status=failed`, When the sequence runs, Then it FAILs with `error="task failed"` and remaining sequences still run. |
| A2-21 | Given polls never reaching terminal within budget, When polling exhausts, Then the sequence FAILs with `error="task polling exhausted"`. |
| A2-22 | Given HTTP errors on post/poll in async mode, When raised, Then labels match sync (`HTTP <status>`/class-only) and no token value is printed. |
| A2-23 | Given outcome texts `foi encontrado` / `não foi encontrado`, When sequence 5 is evaluated, Then the not-found expectation passes; existing alternatives unchanged. |

### 12.9 Frozen-feature impact, Plan 79 correction, outcome placeholder (decisions g, h)

- **Frozen impact:** ACC-001…066 stay green; ACC-010/011/012
  wording is compatible because the draft is additive session
  state and trio/new-session semantics are untouched;
  `features/**` zero-diff in this slice. Any future Gherkin change
  requires explicit human freeze review (this §12 proposes deltas
  only).
- **Plan 79 ASM-6 correction (dated append at delivery, substance
  frozen here):** ASM-6 is closed as follows. Fork B never calls
  the aggregator: the exact endpoint returns the best applicable
  coupons for that store+cart by definition, so an aggregator call
  on B is redundant paid spend. Fork A reserves shipping before
  exact checks: after `aggregator_coupons` (0.01), an exact call
  (0.03) for a store is allowed only if the remaining budget still
  covers it **plus** 0.02 per finalist for `shipping_quotes`
  (`remaining >= 0.03 + 0.02 × n_finalists` after that
  reservation); otherwise skip exact checks and quote shipping on
  aggregator finalists. At the default 0.05 cap this yields
  aggregator-only on A. Converged answers stay within cap;
  unverified/blocked terms are labeled partial, never full.
  Backend allocation remains model/prompt discipline under the
  hard guard — no backend cap change.
- **Files at delivery:** `apps/buyer-api/**` (tools/agent/stores/
  main-reads/worker-parity via `save()`), `prompts.py` bullets,
  `benchmarks/chat_sequences.py` + tests, buyer/frontend pin tests,
  Plan 79 dated append, this §12.9b. `features/**`, `infra/**`,
  `benchmarks/run.py`, `pyproject.toml` zero-diff.

#### 12.9b Outcome (2026-12-15, branch `slice/context-lock-naming`, base main `65ea3fb`)

Gauntlet run specifier → coder → cleaner → architect → hardender →
QA (author ≠ reviewer; downstream reviewers fed diff + raw gates +
A2 ids only). Loops: specifier step-cap ×1, coder step-cap ×2,
cleaner step-cap ×1 (+ complexity extraction `main` cc 11→8),
hardender step-cap ×1 (+ stale-pin fix loop ×3 inside stats
collection), mutation ×1 (12 survivors killed via root-mirror tests;
6/6 manual probes for mutmut blind spots: nested wrapper lock call,
benchmarks async path ×4, prompt substring ×1 — prod restored
byte-identical after each probe). Architect: PASS (deps 4/4 KEPT;
save()-sync layering tension recorded non-blocking). QA verdict:
see PR body (independent PASS required before merge).

Implementation (touches only `apps/buyer-api/**`,
`packages/shared-python/src/shared_python/prompts.py`,
`apps/web/src/App.test.tsx` (test-only pin),
`benchmarks/chat_sequences.py` + tests, `tests/**`, Plan 79 dated
append, this §12; `features/**`, `infra/**`, `pyproject.toml`,
`benchmarks/run.py`, seller-api zero-diff):

- Lock-on-read: `product_catalog` detail success (exact §12.2
  predicate; search never locks) writes `draft_product_id` /
  `draft_store` / `draft_product_name` via agent state (best-effort
  `.set` else mapping; bare contexts skip silently). Draft keys are
  disjoint from the commit trio — a read can never masquerade as
  `outcome.commits`. `commit_order` clears draft + overwrites trio
  (ACC-010); `clear_product_lock` clears draft+trio, keeps history,
  config, and session title (ACC-011). Read stays free (absent from
  `TOOL_PRICES_USDC`, no `executor.execute`, ledger untouched).
- Context line: `build_agent` splices `produto atual: <id> (<name>)
  — loja <store>` (segment-omitting variants) immediately before
  the PT-only bullet; no draft → prompt byte-identical to
  `SYSTEM_PROMPT`; PT law stays last in the built prompt.
- Budget guidance: two `SYSTEM_PROMPT` bullets — chosen-store path
  exact+shipping only, never aggregator; open path aggregator
  first, reserve 0.02/finalist shipping, exact only if the cap
  covers call + reserved shipping; partial labeled partial. Plan 79
  ASM-6 dated correction appended (§9 there). Backend cap/guard
  unchanged.
- Naming: `SessionRecord.title` (additive, schema v1; absent-title
  items tolerated). `save()` choke-point in both stores promotes a
  non-empty stripped `draft_product_name` (never empty-overwrite),
  covering sync and async write-back. Reads prefer stored title,
  else derived first-user-message title (Plan 69 pins intact).
  Frontend already renders `summary.title` via
  `truncateLabel || "Nova conversa"`; test-only pin added, no prod
  change (short-id/date fallback rejected — breaks Plan 69 pins).
- Runner async: `--async` argv token or `CHAT_SEQUENCES_ASYNC`
  (`1`/`true`/`yes`) → `POST /chat/tasks` (202) + poll to terminal;
  `completed` evaluated like sync, `failed` → `task failed`,
  exhaustion → `task polling exhausted`; sync default unchanged.
  `_NOT_FOUND_PATTERN` gains `foi encontrado`.

Gates (principal-run; mutation gate re-run standalone on the identical
tree after the aggregate run's mutation leg was lost to a harness
restart — same tree, `survived=0 unchecked=0`):

```
PASS test       (3638 passed, 29 skipped)
PASS lint
PASS complexity (743 functions, 0 at/over CRAP 10)
PASS deps       (4 contracts kept)
PASS duplication (28 clones, 0.78%)
PASS mutation   (survived=0, unchecked=0)
```

ACC-001…066 green (`features/` 80 passed, 29 skipped in the gate's
test leg). **No live runs in this slice** — the coordinator deploys
BuyerLambda and re-runs `benchmarks/chat_sequences.py --async` live
within the <$0.10 cap (sync coupon-turn Lambda 29000ms timeouts were
the false-fail class this transport fixes). Live LLM fork discipline
remains prompt-only until that rerun evidences it (§12.11).

### 12.10 Tests and mutation-sensitive branches (decision i)

- **Lock:** each A2-01…A2-07 payload class (success unfiltered/
  filtered, every no-lock class, search-untouched, replace,
  store set/clear, name absent/empty/non-string, commit-clears-
  draft, clear-clears-draft+trio); bare-context (no agent/state)
  no-raise pin; zero-spend pin (no `executor.execute`, ledger
  unchanged, absent from `TOOL_PRICES_USDC`).
- **Context line:** all four formats, absent-draft byte-identity,
  built-prompt PT-last-line, in-turn draft visible next turn.
  Update the `system_prompt is SYSTEM_PROMPT` identity pin to
  equality-when-no-draft (coder test touch, noted §12.11).
- **Prompt:** the five §12.4 substrings (whitespace-normalized),
  all CAT-18 pins, PT-last-line, cap/guard prices unchanged.
- **Title:** default `None`; InMemory+Dynamo round-trip incl.
  `save()` UPDATE and create item; absent-title old-item tolerance;
  sync path (A2-13) and async write-back path (A2-14) promotion;
  precedence (A2-15) incl. all Plan 69 derived pins; clear-survives
  (A2-16); new-session fallback (A2-17); frontend list pin.
- **Async runner (fake transport, offline):** flag and env
  enablement + sync-default identity; queued→running→completed
  lifecycle with session chaining; `failed` → `task failed`;
  exhaustion/unknown-status → `task polling exhausted`; HTTP
  post/poll errors class-only with no token leak; missing
  `task_id` in 202 body.
- **Regex:** `foi encontrado`, `não foi encontrado`, full-sentence
  pin; existing alternatives still match.
- **Mutation-sensitive branches for the hardender:** draft-vs-trio
  key names (masquerade mutant), each no-lock guard, store
  set-vs-clear inversion, name-empty title guard, `save()`-sync
  direction (promote-only, never erase), precedence order,
  commit-clears-draft vs retain, context-line segment omission,
  async terminal set {completed, failed} only, both error labels,
  `foi encontrado` substring presence.

### 12.11 Risks

- `test_agent.py` asserts `system_prompt is SYSTEM_PROMPT`
  (identity): `build_agent` splicing must relax it to
  equality-when-no-draft without weakening the CAT pins.
- Dynamo `save()` gains `title` in the CAS UPDATE expression —
  version-conflict/retry paths (incl. `_persist_session` reload)
  must stay green; a title-only regression test is required.
- Bare tool contexts in existing catalog tests carry no
  agent/state: the wrapper's best-effort lock guard (§12.2) is
  load-bearing; removing it breaks CAT-01…23 fixtures.
- Built-prompt splice order (§12.3) is pinned so a future prompt
  edit cannot silently demote the PT-only law from last position.
- Live LLM behavior remains unproven offline (§9): fork-B exact-
  only and A2 reserve-shipping are prompt discipline under the
  hard guard until a live `chat_sequences.py` rerun evidences
  them; seq. 4 may now search instead of clarifying (watch live).

## 13. Working spec — state sync-back: Strands `AgentState` deepcopy isolation (2026-12-15, branch `slice/state-syncback`)

> **Status: WORKING SPEC — substance frozen by the principal under the
> coordinator-relayed human authorization for this slice** (brief:
> fix bounds, tests, gates, commit+push+PR, never merge — same relay
> pattern as §10/§12). Coordinator-verified root cause (human goal,
> treated as given). This §13 is the frozen-substance half:
> acceptance ids SS-01…SS-12. Gherkin-shaped deltas live ONLY in this
> section — `features/**` zero-diff, proposal-only in this section;
> no delta is presented as already approved. English throughout.

### 13.1 Root cause and live evidence

- Strands 1.69 `AgentState` deep-copies the dict passed to
  `Agent(state=...)` (`strands/types/json_dict.py`:
  `self._data = copy.deepcopy(initial_state)`); public API is
  `get`/`set`/`delete` only — no `to_dict`.
- `StrandsTurnRunner.run` passes `request.agent_state` into
  `build_agent` → `Agent(state=...)` (turn_runner.py:178,
  agent.py:176-182), calls `agent(...)` (turn_runner.py:188), then
  reads the still-pristine `request.agent_state` for commits
  (turn_runner.py:192-194). Tool `state.set` writes land only in the
  agent's internal copy.
- Consequences (sync and worker paths alike): the §12.2 draft lock
  is lost, the commit trio is never persisted (`outcome.commits`
  always `[]` in production), and `save()` title promotion
  (stores.py:308-312) never fires from a live draft.
- Why A2 tests missed it: `test_turn_runner.py` fakes mutate
  `request.agent_state` directly (e.g. :201-208); tool tests use a
  fake `_State`/`SimpleNamespace` and read it back
  (`tests/test_context_lock_hardening.py:57-65`). Neither exercises
  the real deepcopy boundary.
- Live evidence: seq. 7 session `agent_state` = trio defaults only;
  title derived, never promoted (coordinator-verified).

### 13.2 Design bounds (pinned semantics; coder chooses mechanics)

- **Single-sourced schema list.** One module-level constant, defined
  in exactly one place in production code (coder's choice of module,
  e.g. `turn_runner.py` or `stores.py`), importable from tests. It
  lists every key sync-back propagates — today exactly six:
  trio `product_id`, `locked_store`, `coupon_code`
  (`stores._TRIO_DEFAULTS`, stores.py:142) + draft
  `draft_product_id`, `draft_store`, `draft_product_name`
  (§12.2). No second literal copy of the list in production code.
- **Sync-back rule, per schema key:** read via public
  `AgentState.get` only (see verification duty below). Key
  **present** in `agent.state` (including present-`None`) → set
  `request.agent_state[key] = value`. Key **absent/deleted** in
  `agent.state` → remove `key` from `request.agent_state` if present
  (absent on both sides stays absent — no spurious `None` keys).
  Non-schema keys in `request.agent_state` are untouched; non-schema
  keys in `agent.state` are ignored.
- **Clear semantics pinned:** `clear_product_lock` and
  `commit_order`'s draft clearing write *present-`None`* via
  `state.set` (tools.py:62-64, 92-95), so after sync-back those keys
  are **present with `None`** in `request.agent_state`, not removed.
  Removal happens only on true absence/deletion (SS-04). This
  preserves ACC-011 (no commit; `.get` yields `None`) and the
  `save()` title guard (never overwritten with `None`).
- **In place, in order:** sync-back mutates the
  `request.agent_state` *object* (never rebinds it — the worker
  holds the same object, worker.py:343-351, and deep-copies it after
  the run, worker.py:427), after `agent(...)` returns and **before**
  `TurnOutcome`/`_commits_from_agent_state` construction
  (turn_runner.py:192-195). Caller `save()` then persists synced
  state with no `worker.py` change (zero-diff expected; any
  `worker.py` change requires recorded evidence that in-place
  runner mutation is insufficient).
- **Public API only.** Sync-back reads exclusively through
  `AgentState.get`. No `_data` (or any private attribute) access, no
  `vars()`/`__dict__` scraping, no deepcopy of the state object.
- **No-state no-op.** If `agent` carries no `state`, or `state` has
  no callable `get` (existing fake-`agent_factory` tests), sync-back
  skips silently and leaves `request.agent_state` exactly as the
  (fake) call left it — construction-conformance tests stay green.
- **Initial read unchanged.** `build_agent`'s
  `_system_prompt_for(state)` (agent.py:49-56, 174) still reads the
  pre-turn request dict: previous turn's persisted draft drives the
  context line; sync-back must not move or alter that read.
- **`get` verification duty — RESOLVED by principal probe
  (strands-agents 1.69.0, installed):** `AgentState.get(key)` takes
  exactly one argument (a sentinel default raises `TypeError`) and
  returns `None` for BOTH a missing key and a present-`None` key —
  per-key `get` alone cannot distinguish them. The public no-arg
  `AgentState.get()` returns a deepcopy of the entire state dict
  (documented "or entire data dict"; strands' own `Agent` serializes
  state exactly this way), so presence-vs-absence IS publicly
  observable without `_data`. Sync-back therefore reads presence and
  values via public `get` (snapshot membership test for real
  `AgentState`; dict-like fake states in existing tests may use a
  sentinel-default per-key read — coder mechanics, but the real-
  `AgentState` path must never conflate missing with `None`;
  SS-03/SS-04). Propagation stays schema-bounded: only schema keys
  are ever written into or removed from `request.agent_state`.

### 13.3 Acceptance — SS-01…SS-12 (draft Gherkin deltas, §13 only)

| id | Given / When / Then (one line) |
|---|---|
| SS-01 | Given a real Agent whose scripted model calls `product_catalog` detail successfully, When `StrandsTurnRunner.run` returns, Then the draft trio is the locked values in `request.agent_state`, the commit trio is untouched, and `outcome.commits == []`. |
| SS-02 | Given a real Agent whose scripted model calls `commit_order`, When `run` returns, Then the trio equals the commit in `request.agent_state`, draft keys are present-`None`, and `outcome.commits == [OrderCommit(...)]` from the synced state. |
| SS-03 | Given trio+draft populated, When the model calls `clear_product_lock`, Then all six schema keys are present-`None` in `request.agent_state`, `outcome.commits == []` (ACC-011 intact). |
| SS-04 | Given a schema key deleted/absent in `agent.state` (real `AgentState`), When sync-back runs, Then the key is removed from `request.agent_state`; Given a present-`None` key, Then it is set to `None`, not removed. |
| SS-05 | Given the single schema constant, Then it equals `set(stores._TRIO_DEFAULTS)` ∪ `{draft_product_id, draft_store, draft_product_name}` exactly (six keys today), and every key written by `commit_order`/`clear_product_lock`/`_clear_draft`/`_maybe_lock_draft` (grep/AST-enumerated in tools.py) is in it — a future writer key fails the pin until the constant is deliberately extended. |
| SS-06 | Given the slice diff, Then sync-back reads only via `AgentState.get`: no `_data`/private-state access, no `vars()`/`__dict__` scrape anywhere in added code (grep pin over the diff). |
| SS-07 | Given `agent(...)` returns, When the runner builds `TurnOutcome`, Then sync-back has already run, `request.agent_state` identity is preserved (in-place), and `worker.py` is zero-diff. |
| SS-08 | Given a persisted draft from a previous turn, When `build_agent` builds the prompt, Then `_system_prompt_for` reads the pre-turn dict unchanged (context line present; no-draft prompt byte-identical to `SYSTEM_PROMPT`). |
| SS-09 | Given a turn ending in a draft lock, When the caller saves (sync persist and worker `_apply_to_session`→`save()`), Then stored `agent_state` carries the synced draft keys and `save()` title promotion fires from `draft_product_name` (A2-13/A2-14 paths actually fed). |
| SS-10 | Given SS-01…SS-03, Then their evidence is real-Agent runner tests (§13.4) — dict-mutating fakes alone never satisfy SS-01…SS-03. |
| SS-11 | Given the full suite, Then ACC-001…066 and all existing suites stay green (incl. A2 pins and fake-factory `test_turn_runner.py`); `features/**` zero-diff. |
| SS-12 | Given the slice diff, Then touches are only `apps/buyer-api/**`, `tests/**`, `docs/plans/77-chat-sequences.md`; no `features/**`, `infra/**`, `pyproject.toml`/`uv.lock`, seller-api, or new-dependency changes. |

### 13.4 Real-Agent test layer (normative)

- SS-01…SS-03 tests run at **runner level**: a **real** Strands
  `Agent` (via the default `build_agent`, or a factory that calls
  it) driven through `StrandsTurnRunner.run`, with real tool
  dispatch (`commit_order` / `product_catalog` /
  `clear_product_lock` receiving the genuine `tool_context`).
  Precedent for construction: the `_FakeModel(Model)` in
  `apps/buyer-api/tests/test_agent.py:571-657` — extend that idea
  from construction to *execution*.
- **Fake model, generically:** a scripted fake model acceptable to
  strands 1.69 (e.g. a `Model` subclass whose `stream` yields a
  scripted `toolUse` message block for the target tool, then a final
  text/`end_turn` block after the tool result; or an equivalent
  callable-model seam the coder/QA verify against the installed
  1.69 API). No network, no real LLM, no KMS. For SS-01 the
  `product_catalog` tool must be the real bound `PaidTools` wrapper
  over a fake transport returning a detail-success body (precedent:
  `_Transport` in `tests/test_context_lock_hardening.py:68-99`).
- Assertions read **`request.agent_state` after `run` returns**
  (and `outcome.commits` for SS-02) — never only `agent.state`, and
  never a dict the test itself mutated mid-call.
- SS-04 evidence must use a **real** `AgentState` (from a real
  `Agent`, or the strands class directly if importable): delete a
  schema key (public `delete` or test-only tool doing so), run
  sync-back, assert removal; plus the present-`None` contrast.
- **Forbidden as sole SS-01…SS-03 evidence:** `agent_factory`
  fakes that mutate `request.agent_state` directly (the existing
  `test_turn_runner.py` pattern) and tool tests reading a fake
  state's `.data`. Those tests may remain for construction
  conformance; they do not count toward SS-01…SS-03.
- Per-key parametrization: SS-01/SS-02/SS-05 tests must fail if
  *any one* of the six schema keys is dropped from the constant or
  the loop (not only a whole-loop mutant).

### 13.5 Mutation-sensitive branches (for the hardender)

- Absent→set-`None` instead of remove; present-`None`→remove
  instead of set (sentinel-conflation mutants, SS-03/SS-04).
- Each single schema key omitted from the constant/loop (SS-05).
- Sync-back placed after `TurnOutcome` construction (commits read
  stale state → always `[]`, SS-02/SS-07).
- `request.agent_state = <new dict>` rebinding instead of in-place
  mutation (worker keeps the stale object, SS-07).
- Sync-back raising when `agent.state`/`get` is absent (fake-factory
  suites break, SS-11).
- `_commits_from_agent_state` repointed at `agent.state` instead of
  the synced request dict (passes naive real-Agent tests, breaks
  the save/deepcopy contract, SS-07/SS-09).
- `_TRIO_DEFAULTS`/draft-key pin drift (SS-05); `_data` access
  slipping in (grep pin, SS-06 — QA-owned, not a mutation).

### 13.6 Risks and open points

- **Scripted-model feasibility** against the 1.69 stream protocol is
  unproven in-repo (existing `_FakeModel` only constructs, never
  emits `toolUse`). Coder/QA verify; if no offline fake-model seam
  can drive a real `toolUse` dispatch, escalate before falling back
  to fakes (SS-10 forbids fake-only evidence).
- Schema values are `str | None` today; sync-back sets values as
  read. A future mutable-valued key would alias agent/request state
  — extending the schema (SS-05) must revisit copy semantics then.
- No live runs in this slice (consistent with §10–§12): the
  coordinator re-runs `benchmarks/chat_sequences.py` live
  post-deploy; seq. 7 session state is the acceptance witness.

### 13.7 Outcome (2026-12-15, branch `slice/state-syncback`, base main `7c8cfb8`)

Gauntlet run specifier → coder → cleaner → architect → hardender →
QA (author ≠ reviewer; downstream reviewers fed diff + raw gates +
SS ids only). Loops: coder-step-cap ×1 (investigation complete,
code on resume), mutation ×1 (4 survivors in `_state_snapshot`/
`_apply_per_key` killed tests-only + 12 manual probes pinned),
duplication ×1 (cleaner dedupe of an intra-file test clone; mirrors
kept byte-identical except docstring), qa-step-cap ×1 (verdict
complete before the cap). Architect: PASS (deps 4/4 KEPT, no new
import edge). QA verdict: **PASS (SS-01…SS-12)** — independent
own-probe with unseen values through a real `Agent` + scripted
model (catalog detail lock `qa-prod-888`, commit `qa-prod-777`/
`qa_store_x`/`QA10` with populated `outcome.commits`, clear →
six present-`None`, per-key delete-vs-`None`, title promotion,
byte-identical no-draft prompt); frozen suite `80 passed,
29 skipped`.

Root cause (coordinator-verified live + source, §13.1): Strands
1.69 `AgentState` deep-copies the dict passed to `Agent(state=…)`;
tool `state.set` writes landed in the internal copy while the
runner read the pristine request dict — draft lock lost, commit
trio never persisted (`commits` always `[]`), title promotion
never fired. Live witness: seq. 7 session `agent_state` = trio
defaults only, title derived.

Implementation (touches only `apps/buyer-api/**`, `tests/**`, this
§13; `features/**`, `worker.py`, `infra/**`, `pyproject.toml`
zero-diff):

- Schema single source: `AGENT_STATE_SYNC_KEYS` in `stores.py`
  (adjacent to `_TRIO_DEFAULTS`, built from it plus the draft
  trio — one production definition; SS-05 pin enumerates every
  `tools.py` writer key by AST and fails on any future key).
- Sync-back: `_sync_agent_state_back` in `turn_runner.py` runs
  after `agent(...)` returns and before `TurnOutcome`
  construction, mutating `request.agent_state` in place (worker
  deepcopy/save flow picks it up unchanged). Verified against
  strands-agents 1.69.0: per-key `AgentState.get(key)` is 1-arg
  only and conflates missing with present-`None`, so presence is
  read via the public no-arg `AgentState.get()` snapshot
  (strands' own state-serialization seam); dict-like fakes fall
  back to a sentinel-default per-key read; no-state/no-`get`
  agents are a silent no-op. Present (incl. `None`) → set;
  absent → remove; non-schema keys untouched. No `_data`/private
  access anywhere (SS-06).
- Real-Agent test layer (the layer A2 lacked):
  `apps/buyer-api/tests/test_state_syncback.py` (88 tests) +
  root mirror `tests/test_state_syncback_hardening.py` — real
  `Agent` driven by a scripted fake `Model` emitting real
  `toolUse`, real tool dispatch (`product_catalog` bound wrapper
  over fake transport, `commit_order`, `clear_product_lock`),
  assertions on `request.agent_state` after `run`. RED first:
  33 failed / 6 passed against pre-fix code.

Residuals recorded, not hidden: the dict-fake per-key fallback
applies incrementally (a mid-loop getter exception leaves
earlier keys applied — fake-path only; real `AgentState` goes
through the atomic snapshot; pinned as implemented, P9);
duplication margin is thin (0.77% vs 0.8% ceiling — thresholds
locked, no renegotiation); mutable-valued future schema keys
would alias state (§13.6).

Gates (principal-run `./scripts/gates/check.sh`, **exit 0**):

```
PASS test       (3814 passed, 29 skipped)
PASS lint
PASS complexity (747 functions, 0 at/over CRAP 10)
PASS deps       (4 contracts kept)
PASS duplication (27 clones, 0.77%)
PASS mutation   (survived=0, unchecked=0)
```

ACC-001…066 green. **No live runs in this slice** — the
coordinator deploys BuyerLambda post-merge and verifies live:
seq. 7 async two-turn flips, session `agent_state` shows the
draft, title becomes the product name.

## 14. Outcome — chat budget reserve guard + commit guidance (2026-12-15, branch `slice/chat-budget-guard`, base main `a7d2bec`)

Live failures addressed (async sequences 2026-12-15, 8/10): seq3
buy-intent ended in a partial ranking with no commit after the model
exact-checked multiple stores against the 0.05 cap; seq9
primeira30 found PRIMEIRA30 inapplicable on the E2E profile (no
`first_purchase` — coordinator operator-fixes the profile separately;
out of this slice). Gauntlet run specifier-substance (coordinator
brief + Plan 79 §9/§12) → coder → cleaner → architect → hardender →
QA (author ≠ reviewer; downstream reviewers fed diff + raw gates +
BG ids only). Loops: coder/cleaner/architect/hardender/QA step-cap
×1 each (resumed/completed on report); **gate loop-back ×1** (cause:
v1 band guard broke frozen ACC-087/088/089 and mutmut-13 survived;
fixed by ordinal semantics + Decimal-precision pin below, freeze
re-run green). QA verdict: **PASS (BG-01…BG-10)** — independent
unseen-value probes (caps 0.047/0.055/0.085/0.09 shapes, stub-ledger
float `0.01174769657699794`, executor transport/KMS deltas 0/0);
frozen suites run verbatim by QA: 010+001+004 `18 passed, 3 skipped`.

Implementation (touches only `apps/buyer-api/src/buyer_api/hooks.py`,
`packages/shared-python/src/shared_python/prompts.py`,
`apps/buyer-api/tests/test_budget_reserve_guard.py` (new),
`tests/test_budget_reserve_hardening.py` (new), this §14;
`features/**`, seller-api, benchmarks, infra, `pyproject.toml`
zero-diff):

- Reserve guard (backend-owned cap, `BudgetGuardCore.reserve_for` —
  the single seam both the strands hook adapter and
  `PaidCallExecutor.execute` funnel through): after a successful
  ledger reserve for `store_applicable_coupons` (0.03), block iff
  `0 < remaining_after < SHIPPING_RESERVE_USDC` (single-sourced
  `TOOL_PRICES_USDC["shipping_quotes"]` = 0.02) **and** a different
  exact call already passed reserve on this task (per-process
  per-task ordinal map; same `tool_use_id` re-entry exempt;
  insufficient-budget reserves record nothing). On block the
  reservation is released via `settle_for(success=False)` (zero
  spend, no seller/signer call) and a machine-readable payload
  returns: `{"blocked": "budget_reserve", "tool": ...,
  "required": 0.05, "remaining"/"remaining_usdc": <pre-call>,
  "price_usdc": 0.03, "shipping_reserve_usdc": 0.02,
  "guidance": "do_not_retry_store_applicable_coupons; compose …
  call commit_order once …"}`. Aggregator/shipping exempt by
  construction; the frozen `blocked: budget` shape is unchanged.
  **Deviation from the brief's literal band rule, forced by frozen
  acceptance:** the FIRST exact in the band stays allowed because
  frozen ACC-087 (human freeze 2026-12-14) funds agg→applicable at
  cap 0.05 (spend 0.04, shipping budget-blocked) — ledger-identical
  to seq3's first exact; ACC-001/002/004/006/060 pin the same
  first-exact successes. The guard therefore keys on ordinal:
  subsequent exacts in the band block, preserving shipping funds
  (seq3 multi-exact shape). Boundary: `remaining_after == 0` and
  `== reserve` both allowed (B-path exact+shipping at the 0.05
  default works). Plan 79 §9's prompt-only allocation is thereby
  superseded for subsequent exacts; cap values unchanged.
- Commit guidance (prompt): one bullet before the PT-last line —
  on `budget_reserve` do not retry the exact call; compose the best
  offer from aggregator+shipping results already obtained and call
  `commit_order` once; on buy intent always commit once after
  choosing incl. shipping within cap; never end a buy-intent turn
  ranking-without-commit unless the cap is truly exhausted with no
  composed option (then honest partial, labeled). PT law remains
  the last line byte-identical; all CAT-18/A2 pins intact.
- Tests: buyer guard file (17) + root mirror (23 incl. the
  stub-ledger Decimal-precision pin killing the `Decimal(str())`
  unwrap mutant) + hardender root prompt-pin. Hardender hand
  probes M1–M15: 13 killed, M13/M15 equivalent on
  ledger-producible inputs (M13 killed at freeze by the precision
  pin; M15 `was_cancelled` kwarg is unused by both ledgers).

**Seller tie-break FLAG (seq9, evidence-only — seller untouched):**
`_select_best_coupon` keeps the first maximum (strict `>`,
`apps/seller-api/src/seller_api/main.py:442-448`). On the SimData
path `list_coupons()` returns `COUPON_DB` directly (main.py:214-215)
where PRIMEIRA30 precedes ELETRO10 (both 10%, libre_store —
`packages/sim-data/src/sim_data/coupons.py:2,23`), so a tie favors
**PRIMEIRA30**. On the Dynamo path `list_coupons()` sorts by
`coupon_code` ascending (main.py:322), so ELETRO10 precedes
PRIMEIRA30 and a tie favors **ELETRO10** (pinned by
`tests/test_dynamo_catalog_hardening.py:1422,1687,1740`). The
deployed seller therefore returns ELETRO10 as best coupon when
both are eligible, even after the coordinator fixes the E2E
`first_purchase` profile. No seller selection was changed in this
slice. Seq9 expectations unchanged: `Step` has no coupon_code
field and seq9 asserts only text `PRIMEIRA30` + commit
product/store (`benchmarks/chat_sequences.py:73-91,281-292`), so
the observable surface already accepts either coupon; flagging
here per brief instead of silently editing expectations.

Gates (principal-run `./scripts/gates/check.sh` at freeze v2 on the
final code tree, **exit 0**; the earlier freeze-v1 run failed test
(ACC-087/088/089) + mutation (survived=1) and looped back once —
this §14 append is docs-only after the green run, code zero-delta):

```
PASS test       (3854 passed, 34 skipped)
PASS lint
PASS complexity (748 functions, 0 at/over CRAP 10)
PASS deps       (4 contracts kept)
PASS duplication (27 clones, 0.76%)
PASS mutation   (survived=0, unchecked=0)
```

ACC-001…066 + ACC-087…090 green. **No live runs in this slice** —
the coordinator deploys BuyerLambda post-merge, sets the E2E
`first_purchase` profile, and re-runs `benchmarks/chat_sequences.py
--async` live within cap (seq3 is the fix witness; seq9 coupon
outcome subject to the tie-break FLAG above). Residuals: ordinal
map is per-process (container restart resets it; documented
in-code); `reserve_for` docstring still describes only the
`budget` shape (helper docstring carries the new boundary);
duplication margin thin (0.76% vs 0.8% ceiling, thresholds locked).

## 15. Outcome — commit_order behavior: trigger docstring + penultimate prompt bullet (2026-12-15, branch `slice/commit-order-behavior`)

Live failures addressed (async sequences, coordinator traces):
seq3 and seq9 called the correct tools and composed a correct
ranking in text, but `commit_order` was never called — no commit
reached the checkout oracle, so state trio stayed empty despite a
buy-intent turn. Diagnosis ranked:

1. Loop-exit / "LAST" ambiguity (primary): the old docstring said
   "Call this tool LAST, once" without saying *before* the final
   text answer. A text block ends the turn, so a model that
   presents the ranking in text first never loops back to commit.
2. Triggerless docstring: no explicit "call this when the user
   wants to buy and you are about to present the winning offer"
   trigger, and no worked example or null-coupon instruction.
3. Prompt recency + conditioning: the only unconditional
   commit reminders sat mid-prompt or conditioned on
   `budget_reserve`; nothing unconditional anchored the commit
   as the final step immediately before the closing bullet.
4. Nested arg-shape suspected-not-proven: zero attempted commits
   and zero validation errors in the traces (the model emits
   nested cart objects elsewhere without issue), so the nested
   `commit={...}` shape is not implicated by evidence.
5. Position/name clear: `commit_order` is registered, named
   actionably, and present in every tool spec (REG-01 pins).

Changes (only these files; `schemas.py`, `agent.py`,
`tool_trajectory.py`, `features/**`, benchmarks untouched):

- (a) `apps/buyer-api/src/buyer_api/tools.py` — `commit_order`
  docstring only, behavior unchanged: explicit trigger ("call
  this when the user wants to buy and you are about to present
  the winning offer — BEFORE your final text answer, not after
  it, exactly once"), args copied from the most recent tool
  results for this product/store (never from the example), one
  concrete worked example
  (`commit={"store": "libre_store", "product_id": "fone-xyz",
  "coupon_code": "PRIMEIRA30"}`), null case (`coupon_code: null`
  when results confirm no applicable coupon), non-triggers (no
  call for price-only questions, greetings, clarification, or
  when there is no composed offer), no prices/shipping, and
  "after it returns, write your final answer text". The
  dict/`model_dump()` meta-parenthetical was removed from the
  model-facing docstring; the essential note (loop may pass a
  plain dict, normalized here) moved to a plain code comment
  above the function. State trio writes identical.
- (b) `packages/shared-python/src/shared_python/prompts.py` —
  one unconditional bullet inserted immediately before the
  Portuguese bullet (penultimate): final step on buy intent is
  to call `commit_order` exactly once with the winning store,
  product_id and coupon_code (or null) BEFORE the final answer
  text, including blocked-but-composed partial offers (labeled
  partial); commit nothing on non-buy turns or when the cap is
  truly exhausted with no composed option. The Portuguese
  bullet stays byte-identical and LAST, and `_PT_BULLET` still
  occurs exactly once, so the `agent.py` rfind draft insertion
  ([bullet, draft, PT]) holds. No other prompt lines edited.

No schema change: the traces show zero commit attempts and no
validation errors — the failure is the model never choosing the
call, not a rejected call. The model demonstrably emits nested
cart objects for the paid tools, so nested-shape suspicion has
no supporting evidence; the nested `commit` shape and the
ACC-010/state-trio contract stay unchanged. Contingency trigger
for a follow-up human decision: if the coordinator's live rerun
still yields `commits=[]`, or an attempted commit is rejected on
shape, then (and only then) evaluate a flat-wrapper schema as a
separate frozen slice.

No hook implemented: a post-text auto-commit hook would force
semantics the live evidence does not yet justify. Whether a
hook is warranted is a follow-up human decision once the
coordinator reruns seq3/seq9 live with this text-only fix; no
silent hacks in this slice.

Probe description (offline, honest scope): a spec-surface pin
through the real `build_agent`
(`agent.tool_registry.get_all_tool_specs()`) asserts the new
description reaches the model (trigger, BEFORE-final wording,
example values, null wording, no `model_dump`/`coerced`) and
that the schema is unchanged (outer `required=["commit"]`,
inner `store`/`product_id` required, `coupon_code` optional);
the parametrized REG-04 scripted `_ScriptedModel` drives the
real Strands Agent with both `PRIMEIRA30` and null-coupon
commits, asserting the state trio and `model.calls == 2`; prompt
pins in both budget-reserve test files assert the new bullet
substring and PT-still-last. These scripted probes prove
plumbing + spec surface only — they do NOT prove a live model
will choose to call `commit_order`. The live witness is the
coordinator's post-deploy seq3/seq9 rerun; no live/e2e runs in
this slice.

Risks: example-copying (a model could copy the worked example
values instead of its tool results) is mitigated by the
"copied from your most recent tool results ... (never from the
example below)" wording plus prompt pins, but only the live
rerun can confirm the mitigation holds. PT-last and draft-line
pins rely on the penultimate placement; any future prompt edit
must keep `_PT_BULLET` unique and last-to-anchor. The seq9
ELETRO10-vs-PRIMEIRA30 tie-break (§14 FLAG: Dynamo `list_coupons`
sorts by code, so ELETRO10 wins ties) is pre-existing, unchanged
here, and out of scope for this slice.

## 16. Outcome — commit contingency: few-shot transcript + shipping commit-reminder hook (2026-12-15, branch `slice/commit-fewshot-hook`, base main `650a7eb`)

Trigger: the §15 trigger-surface fix was deployed and live-rerun
(2026-12-15); seq3/seq9 STILL returned `commits=[]` — the model ends
the turn with ranking text and never calls `commit_order`. §15's
ranked diagnosis stands: loop-exit asymmetry is primary (a text
block ends the turn; the commit must self-insert before any final
text), with the nested `commit={...}` shape still un-implicated (zero
attempts, zero validation errors in traces).

Changes (only these files; `agent.py`, `tools.py`, `features/**`,
benchmarks, seller-api, infra zero-diff):

- (a) Few-shot transcript — `prompts.py`: an 11-line worked
  buy-intent example inserted as the penultimate block (immediately
  before the Portuguese bullet, which stays byte-identical, unique,
  and LAST): user asks to buy `fone-xyz` at a chosen store with a
  coupon (B-path shape, store set) -> `product_catalog` ->
  `store_applicable_coupons` (best coupon) -> `shipping_quotes` ->
  `commit_order(commit={...winner...})` BEFORE any text -> final
  summary sentence in Portuguese. Header forbids copying example
  values ("shape only — never copy its values; use your own tool
  results"). Pins: presence/order substrings, block <= 12 lines,
  PT-last intact.
- (b) Commit-reminder hook — `hooks.py` only (embedded in the
  existing `BudgetGuard` provider, so `agent.py` and the hooks-list
  composition are untouched): after the first successful
  `shipping_quotes` of an invocation, the adapter appends
  `{"text": COMMIT_REMINDER}` to that tool result's content —
  `Antes da resposta final: se houve intenção de compra, chame
  commit_order com a oferta vencedora.` Once per invocation
  (flag on `BudgetGuardCore`, re-armed on `BeforeInvocationEvent`);
  no-op for other tools, exceptions, and cancelled calls
  (`duration is None`); misshapen/missing results never crash the
  tool call. Feasibility evidence (strands 1.69.0, inspected +
  empirically probed with a capturing scripted model):
  `AfterToolCallEvent.result` is a sanctioned writable field
  (`_can_write` = `result`/`retry`) and an appended text block is
  visible in the next model step's messages; `AfterToolsEvent.message`
  content mutation also works empirically but bypasses the
  writable-field guard, and `agent.messages` appends / the internal
  continuation API are private surface — all rejected as hacks.
  Residual (QA-noted, non-blocking): the due-flag is consumed before
  the result-shape check, so a hypothetical misshapen first shipping
  result would spend the once-per-invocation reminder without
  appending; strands success results are well-formed, so the real
  path is unaffected.
- (c) Flat-schema wrapper: NOT implemented. Probe verdict: the
  real-agent scripted buy-intent probe through `build_agent`
  (catalog -> applicable -> shipping -> commit with the in-process
  winner `ELETRO10` -> PT text) commits with `model.calls == 5` and
  sees the reminder exactly once at the commit step — commit is
  reachable with winner args through the nested schema, so the
  brief's contingency condition (few-shot+hook insufficient) is
  false on probe evidence, consistent with §15 (zero attempts /
  zero rejections). Scripted probes prove plumbing + visibility
  only, never live model choice; if the coordinator's post-deploy
  seq3/seq9 witness still yields `commits=[]`, the flat wrapper
  remains a separate frozen slice decision.

Tests: new root `tests/test_commit_fewshot_hook.py` (14: prompt
pins, core once/exception/cancel/duration-0.0/reset pins, adapter
append+misshapen pins, real-agent buy-intent probe, once-only and
re-arm probes through `build_agent`) + adapter pins in
`tests/test_buyer_hardening.py` (settle append/guard/flag-identity
killing the survived mutmut mutants; wiring pin updated for the
reset callback). ACC-001..066 green inside the test gate.

Gauntlet (time-cut brief: duplication-first, exact files): loops —
adapter-integration x2 (gate run 1: fake settle events without
`result` crashed the append -> shape guard; run 2: exact wiring pin
-> pin updated), mutation x1 (run 3: survived=5 — flag
False->None x2, exception-arg, append text-key x2 — killed by
hardener pins added to `test_buyer_hardening.py`). Final
principal-run `./scripts/gates/check.sh` **exit 0** (run 4,
docs-only §16 append after the green run, code zero-delta):

```
PASS test
PASS lint
PASS complexity
PASS deps
PASS duplication (27 clones)
PASS mutation (survived=0, unchecked=0)
```

QA verdict: **PASS (CF-01..08)** — independent clean-context QA
with its own capturing-model real-agent probe (state trio =
`fone-xyz`/`libre_store`/`ELETRO10`, `model.calls=5`, reminder
counts per step `[0,0,0,1,1]`, re-arm on second invocation),
CF-04 nested-schema spec pin, CF-06 scope check (only `prompts.py`,
`hooks.py`, `tests/**` changed). **No live runs in this slice** —
the coordinator deploys post-merge and witnesses seq3/seq9 async
within cap; live model choice remains unproven offline by design.

## 17. Outcome — history feed: prior turns seed the per-turn agent (2026-12-15, branch `slice/history-feed`, base main `650a7eb`)

> Pre-assigned section identity §17 (appended after §15 at this
> base; no §16 exists yet — do not renumber at merge). Delivered
> ready-tree (coordinator commits explicit paths; this session's
> role lock bars commits). Gauntlet: specifier → coder → cleaner
> (CLEANED) → architect (PASS) → hardender (mutation loop 1,
> below) → QA (PASS, independent probe). Loops: mutation ×1;
> cleaner incomplete-attempt ×1 (resumed same session, finished).

Coordinator finding (verified): `SessionRecord.history` was
persisted (sync + worker append user/assistant entries) for UI
restore but NEVER fed to the model — `build_agent` had no history
input and the runner invoked `agent(request.message)` single-turn.
This slice is the server-side equivalent of the Desafio-1
backend-concat pattern: prior stored text turns seed each fresh
per-turn Strands Agent via its native `messages=` parameter. No
frontend change, no new fetching, no prompt concatenation.

Changes (bounded; `features/**`, schemas, `prompts.py`, `tools.py`,
`stores.py`, `benchmarks/run.py`, task-record schema, infra
untouched):

- (a) `turn_runner.py` — `TurnRequest.history: list[dict]` =
  `field(default_factory=list)` (last field; every construction
  site repo-wide is kwargs-based). `StrandsTurnRunner.run` passes
  `kwargs["history"]` only when truthy (`getattr` idiom mirroring
  `progress`/`tool_trajectory`), stored shape as-is — the runner
  never copies, caps, or flattens.
- (b) `agent.py` — single helper `_messages_from_history` +
  `_HISTORY_FEED_LIMIT = 50` (documented inline: no prior entry
  cap existed, only the 350K-char save guard in `stores.py`).
  `build_agent(..., history=None)` passes `messages=` to `Agent`
  only when flattened non-empty (omitted entirely otherwise, so
  empty-history construction is identical to before). Draft-lock
  line (`_draft_context_line`/`_system_prompt_for`), PT-last
  bullet, budget guard, and commit behavior untouched.
- (c) `main.py` sync chat — `copy.deepcopy(record.history)`
  snapshot BEFORE the current user append (append-before-run
  crash-save semantics unchanged), passed as `history=`.
- (d) `worker.py` `_run_claimed` — `history=copy.deepcopy(
  fresh.history)` at claim. Async enqueue unchanged (no snapshot
  at enqueue, by design); write-back unchanged.

Flatten/cap design (frozen HF-01…HF-13 spec, D1–D4): cap FIRST —
last 50 stored entries pre-flatten (`entries[-50:]`), so invalid
entries burn window slots and older valid entries are never
backfilled (~25 user/assistant turns). Then per entry, in stored
order: dict only; role exactly `"user"`/`"assistant"`
(case-sensitive); content a `str` with non-empty `.strip()`. Emit
`{"role": role, "content": [{"text": content}]}` with text
VERBATIM unstripped; extra keys (`status`, `clarification`,
`task_id`, `commits`, `blocked`) dropped. No merging, dedup,
reordering, system injection, or fabricated tool blocks;
`content=None` assistant entries are skipped (clarification never
substituted). History is TEXT only. The current user message is
the invocation and is never in the history list (both paths).

Evidence (HF-01…HF-11 in `apps/buyer-api/tests/
test_history_feed.py`, 47 tests; root mirror `tests/
test_history_feed_hardening.py`, 8 tests — see mutation note):

- HF-01 real-Agent two-turn probe (scripted fake model capturing
  `stream` messages through real `StrandsTurnRunner` +
  `build_agent`): turn 1 captured `[(user,[M1])]`; turn 2
  captured exactly `[(user,[M1]), (assistant,[A1]), (user,[M2])]`.
- HF-02 empty invariance (exact pre-existing factory kwarg sets;
  no `messages` key in captured `Agent` kwargs); HF-03 runner
  pass-through (60-entry and tuple histories reach the factory
  whole); HF-04 skip rules; HF-05 verbatim pin; HF-06 cap
  boundaries (50→50, 51→starts at entry 2, invalid-burns-slot);
  HF-07 sync plumbing incl. raising-runner crash case; HF-08
  worker plumbing; HF-09 deepcopy isolation incl. nested
  mutation; HF-10 prompt byte-identical apart from the untouched
  draft line; HF-11 no fabrication/no merge/no dedup.
- QA independent probe (own fake model, own run):
  `TURN1 captured: [{"role": "user", "content": [{"text":
  "QA-M1"}]}]` then `TURN2 captured: [... (user QA-M1),
  (assistant QA-A1), (user QA-M2)]` — `PROBE_ASSERTIONS_PASS`;
  QA verdict PASS, HF-01…HF-11 agree, ACC-001…066 no regression
  (`features/` diff empty).

Gate runs (`./scripts/gates/check.sh`): run 1 FAIL — test/lint/
complexity/deps/duplication PASS, mutation `survived=45
unchecked=0`. Root cause: the mutmut sandbox copies only root
`tests/` + `src/` into `mutants/`, so `apps/buyer-api/tests/**`
is never collected there; the 45 survivors were exactly the new
lines (`_messages_from_history` ×29, `build_agent` ×5,
`StrandsTurnRunner.run` ×7, `_run_claimed` ×4). Loop-back 1 to
hardender added the self-contained root mirror (established
`*_hardening.py` pattern), mapping every survivor index to a
kill, with temporary-mutant proofs and production SHA-256
restored identical. Run 2 (loop-back verification; ADR 0005 bars
advancing on a red gate): PASS test (4099 passed, 34 skipped;
coverage TOTAL 99%; `agent.py`/`turn_runner.py`/`worker.py`
100%), PASS lint, PASS complexity (777 functions, 0 at/over
CRAP 10), PASS deps (4 kept, 0 broken), PASS duplication
(0.73% duplicated lines), PASS mutation (`survived=0
unchecked=0`, 7605 mutants; 2 pre-existing timeouts ignored by
the gate script).

Honest scope: scripted fake-model probes prove plumbing +
flattening only — they do NOT prove a live model recalls context
well. Live witness is the coordinator's post-deploy run (seq7 +
a manual two-turn context probe within the 50-entry cap); no
live runs in this slice. Carried risks: (1) first seeded message
may be assistant/consecutive same-role after filtering — offline
`Agent` accepts the seed, live Bedrock tolerance unverified, no
repair fabricated; (2) 50-entry cap bounds count, not chars (one
huge entry can dominate within the 350K save guard; per-entry
truncation would break verbatim); (3) anchor-mismatch discarded
worker write-backs may be absent from later turns (pre-existing
write-back gating, unchanged); (4) prior tool calls/results are
not replayed — text-only by design. History carries no prices
into the commit path; `commit_order` args still derive from tool
results/agent state.


## 18. Outcome — catalog-v2 tonight slice (2026-12-15, branch `slice/catalog-v2-tonight`, base `a48b1a2`)

Built (sim-data generation, no 160 hand literals; legacy 104 literals
byte-identical in id/name/brand/category/prices/weight): catalog grows
104 → 264. New buckets appended in `catalog.py` via compact
`_V2_<B>_LINES`/`_V2_<B>_VARIANTS` tables expanded line-major /
variant-minor to target: phones 34 (digit 5, `ph`), audio 32 (6, `au`;
11 lines incl. Echo Dot per principal correction B), gaming_pc 34
(7, `gp`), smart_home 30 (8, `sh`), accessories 30 (9, `ac`).
`product_id = prod_{digit}{seq:03d}{code}{suffix:03d}`,
`suffix=(seq*137+digit*11)%1000`; store rotation seq0-based %4:
all-3 / (china,libre) / (libre,mara) / (china,mara); per-store prices
via `derive_price_brl(store, product_id, anchor)`.

Keywords (single source in `catalog.py`): `CATEGORY_KEYWORDS` (9
categories incl. legacy electronics/hardware/furniture/software) +
`PRODUCT_EXTRA_KEYWORDS` (legacy phones/audio/TVs/mice/monitors/
chairs/desks/arms/smart speakers/consoles/smartwatches), materialized
sorted-union onto every record; `CATEGORY_KEYWORDS` exported from
`sim_data/__init__.py`.

Search contract (seller `GET /catalog/products/search`, buyer
`product_catalog`): name query matches the normalized haystack
(name+brand+category+keywords, `.get`-tolerant); brand matches brand
only; new `category` param matches exact normalized category OR
substring of any normalized keyword; AND-combined, sort (normalized
name, product_id), cap 10 unchanged; 422 only when name+brand+
category all absent/empty (`"name, brand or category is required"`);
projection `{product_id,name,brand,category,stores}`. Buyer threads
`category` through `search_products`/`_product_catalog_search`/
`_search_validation_error`/model wrapper (docstring: triangulate
category+brand in one call); Dynamo items gain `keywords` via
`_product_record_from_item`.

Params/pricing changed: shipping repriced in sim-data only
(`SHIPPING_BASE` china 9.90/libre 14.90/mara 0.00; per-km
0.09/0.13/0.02; mara free threshold 150 → 199, below-threshold flat
20.00 still the oracle constant; distances +30130-000:45,
+90000-000:120; `SHIPPING_TABLE` express = 2.2x standard base).
Seller shipping stays method-independent. Coupons appended after
SETUP25 (legacy untouched): CELULAR35 (libre 35%, phones, min 500),
AUDIO40 (china 40%, audio, min 150), SMART5 (mara 5% first-purchase,
smart_home, min 100) — category-exact, no existing applicable flips.

Tie-break: `_select_best_coupon` — equal discount_pct replaces iff
candidate is first-purchase-only and incumbent is not; else incumbent
(source order) kept. Flipped dynamo pins: acc029 cart, rounding leg,
direct source tie, applicable-resource dynamo leg (all → PRIMEIRA30,
justification comments added). Sim-data insertion-order outcomes
unchanged (PRIMEIRA30 already first).

Pickup guard: prompt bullet after the shipping_method/CEP line;
model `shipping_quotes` wrapper returns `{blocked:"pickup_selected",
reason:"shipping_method_pickup", required:0.0, price_usdc:0.0, ...}`
without delegating when `shipping_method == "pickup"` (principal
correction A); non-pickup delegates unchanged.

Flags: oracle copy-sync DEFERRED (ACC-041/042/062 data legs + ACC-006
Background STOP-AND-FLAG) — `oracle.py` and its pins untouched, so
sim-data (264) intentionally diverges from oracle (104) until the
sync slice; infra Dynamo seeding of `keywords` is coordinator-owned.
Spec §8 bare keyword acceptance (`smartfone`, `fone de ouvido`)
ranks 44/31 by name — outside the unchanged cap-10 window; pinned
instead via brand-triangulated queries in
`tests/test_catalog_v2_hardening.py`.

CEP fallback addendum (coordinator live diagnosis — any non-table CEP
422'd shipping): `postal_distance_km()` in sim-data normalizes
hyphenated/bare CEPs, prefers `POSTAL_CODE_DISTANCE_KM` table values,
else derives `5.0 + float(int(digits[:5]) % 430)` km (deterministic
5..434 km, no live API); invalid formats raise the user-clear detail
`"CEP inválido: informe 8 dígitos (ex.: 01310-000)"`. Seller
`_shipping_cost` resolves distance first (invalid → 422 for every
store incl. mara; valid arbitrary CEPs price normally), buyer
`shipping_quotes` wrapper relays a 422 detail as additive `"message"`.
Oracle divergence flag extends: oracle still rejects non-table CEPs
until the deferred copy-sync.

### §18 freeze addendum — gauntlet completion (2026-12-15, principal)

Aggregate run 1 (pre-review) FAILed test/complexity/mutation; loops
per cause (max 2): test stale pin (coder, loop 1), complexity CRAP 14
in `_normalized_name_if_match` (cleaner split into
`_name/_brand/_category_query_matches`, cc ≤ 7; loop 2 after a
step-cap attempt), mutation 45 survived + 37 unchecked (hardender
root-mirror `tests/test_catalog_v2_mutation_hardening.py`; loop 2
coder equivalent-mutant refactors in `postal_distance_km` /
`_shipping_resource`). Architect PASS (4 import-linter contracts
kept; `oracle.py`/`features/*.feature`/`infra/**` untouched by the
production diff). QA BOUNCE loop 1 on ACC-027's two legs resolved by
syncing ONLY the step-binding copies in
`features/steps/seller_steps.py` (coupon list +3 entries; shipping
8.25→15.55) under the coordinator ruling — `.feature` texts
unchanged; QA re-verdict PASS (80 passed, 34 skipped; ACC-004/027/
029/030/041/042/062 green). Seller↔oracle shipping divergence
(006 Background base 8.00/0.05, threshold 150 vs sim-data
14.90/0.13, threshold 199) remains the STOP-AND-FLAG re-freeze item
for the follow-up copy-sync slice (ACC-041/042/062 + Background
amended together with `oracle.py` literals).

Aggregate rerun at freeze (`./scripts/gates/check.sh`, exit 0):
PASS test (4351 passed, 34 skipped), PASS lint, PASS complexity,
PASS deps, PASS duplication, PASS mutation (`survived=0
unchecked=0`, 7853 mutants; 3 pre-existing timeouts ignored).
No live runs/reseed in slice (coordinator reseeds Dynamo + deploys
Seller+Buyer + witnesses search/pickup/seq9).

## 19. Outcome — ranking-totals verify slice (2026-12-15, branch `slice/ranking-totals-verify`, base `00f3ae7`)

Live bug (coordinator-verified, session 19fc140b trace): the model
crowned `mara_stores` total R$853,44 (free shipping, CASA20) over
`china_store` R$728,87 (TECH25) — declared winner by discount /
free-shipping appeal, NOT lowest total — and restated the total as
savings ("economiza R$853,44"). Human freeze relayed by the
coordinator: prompt rule + deterministic TRACE flag + regression
sequence; no live runs in slice (coordinator deploys and witnesses
SEQ11 + a session-replay probe).

Prompt (`prompts.py`, before the worked buy-intent example; PT
bullet remains last): mandatory totals table when comparing ≥2
stores with columns `Loja | Preço | Cupom | Desconto R$ | Subtotal |
Frete | TOTAL`; winner rule verbatim-honest ("Vencedor = MENOR
TOTAL (preço − desconto + frete). Maior desconto % ou frete grátis
NUNCA decidem sozinhos."); numeric few-shot trap (generic store X
25% off TOTAL R$ 728,87 beats store Y free-shipping R$ 853,44; a
TOTAL is never restated as savings). Placement before the worked
example is forced by the frozen penultimate-block pin
(`tests/test_commit_fewshot_hook.py`, ≤12 non-empty lines).

Backend verify (additive, no user-visible blocking/correction):
the trajectory collector captures, from FULL pre-truncation result
payloads on done outcomes only, per-store exact
`subtotal_after_discount` (`store_applicable_coupons`; store from
call params) and standard-method shipping cost (`shipping_quotes`;
store from payload else params; strands `content[].json` payloads
unwrapped defensively; last observation per store wins; bools /
non-numerics rejected). `build_comparison` joins stores present in
both maps and, for ≥2 joined stores, computes
`{stores: [{store, total}]` sorted by (total, store),
`best_store`, `best_total`, `winner_mismatch}` where total =
round(exact + shipping, 2) and `winner_mismatch` is true iff the
committed (`commit_order` trio) store exists and differs from
`best_store`. Attached at finalize via `TurnOutcome.comparison` →
`_finalize_turn(comparison_payload=...)` (sync `/chat` and worker)
→ TRACE record field `comparison` (`traces._RECORD_FIELDS`; absent
when <2 comparable stores or data missing — never fabricated).
Declared-text winner parsing is explicitly out of scope.

SEQ11 `ranking-totals-winner` (11th sequence; `MAX_SEQUENCES`
10→11): derived at build time from sim-data — sorted-catalogue
first product with ≥2 priced stores, a unique max-discount-%
store (pct > 0) distinct from the unique min-total store.
Eligibility excludes first-purchase-only coupons (SEQ11 user
first-purchase state is not pinned); shipping mirrors the seller
composition at CEP 01310-000 (sim-data base/per-km; mara ≥199.00
pre-discount free, else oracle flat 20.00). Chosen case:
`fone-abc` — china_store 0% total 167.55, libre_store 10%
(ELETRO10) total 173.68, mara_stores 0% total 145.04. The
max-discount store (libre_store) LOSES on total; SEQ11 asserts
commit store == mara_stores (computed min-total) and outcome text
contains it. Trap cases exist in current sim-data (no constructed
catalog needed); the ≥199 mara band keeps the pre-existing
sim-data (199) vs oracle (150) divergence flag from §18 — SEQ11's
mara price (125.04) is below both thresholds.

Gauntlet loops (principal): gates run 1 FAIL — fewshot block
19>12 (loop 1 coder: ranking block moved before the worked
example), CRAP 21 in the SEQ11 recomputation test (loop 1
cleaner: test split into cc≤6 helpers + internal clone dedupe in
`chat_sequences.py`; duplication margin thin at 0.73%), mutation
blocked by the test failure. Run 2: test/lint/complexity/deps/
duplication PASS, mutation FAIL `survived=30` all in new code
(loop 1 hardender: 14 killing tests rooted in `tests/` — mutmut
collects root `tests/` only, so buyer-test-tree pins did
not count; zero equivalent mutants). Architect PASS (4 contracts
kept; benchmarks→shared/sim-data imports follow `benchmarks/run.py`
precedent but sit outside import-linter `root_packages` — INFO
only). QA PASS with own totals probe (china_store 728.87 vs
mara_stores 853.44 shape → `winner_mismatch=true` iff mara
committed) and independent SEQ11 recomputation.

Aggregate rerun at freeze (`./scripts/gates/check.sh`, exit 0):
PASS test (4514 passed, 34 skipped), PASS lint, PASS complexity
(863 functions, 0 at/over CRAP 10), PASS deps, PASS duplication
(0.73%), PASS mutation (`survived=0 unchecked=0`, 8103 mutants;
3 pre-existing timeouts ignored). No live runs in slice
(coordinator deploys Buyer + witnesses SEQ11 + session replay).

## 20. Outcome — ranking follow-up: feasible B-path SEQ11 + anti-unverified-coupon prompt (2026-12-15, branch `slice/ranking-followup`, base main `70d3c12`)

Coordinator live evidence (SEQ11 witness run): the model committed
`china_store` + `AUDIO40` (total claimed 104,67) WITHOUT exact
verification — the exact call was blocked `budget_reserve` after
aggregator + 2× shipping spent (0.01 + 0.02 + 0.02 = 0.05).
`comparison` was correctly absent/null: no store had both exact and
shipping, so no verified totals could be joined. Backend
comparison/`winner_mismatch` semantics are kept as-is in this slice —
absent when <2 verified totals is CORRECT and must not be loosened to
fabricate a comparison.

Two design flaws in the §19 SEQ11 as written:

1. **Infeasible at the default cap.** The expected trajectory
   aggregator (0.01) + exact (0.03) + shipping (0.02) = 0.06 exceeds
   the default per-turn cap 0.05 (`TOOL_PRICES_USDC`), so the exact
   call could only ever be blocked after an aggregator call plus
   shipping calls — exactly what the witness run showed.
2. **Unverified public coupon.** Aggregator coupons are public and
   unconfirmed. `AUDIO40` (china_store, 40%, min 150) is
   `category: "audio"`; `fone-abc` is `electronics`, so the seller
   exact filter rejects it (157.20 × 0.6 + 10.35 = 104.67 claimed).
   The model committed it from the aggregator listing alone.

Redesign (B-style verified path, feasible at 0.05): free catalog
prices predict the finalist → ONE exact call (0.03) on the predicted
winner → shipping (0.02) → commit with the EXACT-confirmed coupon
(`best_coupon` returned) or no coupon. Paid cost 0.03 + 0.02 = 0.05
≤ default cap, computed from `TOOL_PRICES_USDC` in the offline
derivation test. SEQ11 trajectory now asserts
`store_applicable_coupons + shipping_quotes + commit_order` only (no
aggregator); the user message asks for the lowest confirmed total
with the cheapest store's coupon verified before shipping.

Derivation (`_ranking_trap_case`, recomputed at build time from
sim-data): the first sorted product with ≥2 priced stores, a unique
max-discount-% store (pct > 0, exact-eligible: category / min-total /
first-purchase gates, CEP 01310-000 shipping) distinct from the
unique verified min-total store, AND a unique lowest catalog price
equal to that verified min-total store (`_predicted_winner_store`) —
so one exact call on the free-data prediction confirms the winner.
Chosen case remains `fone-abc`: china_store 157.20, 0% verified,
total 167.55; libre_store 175.70, ELETRO10 10% verified, subtotal
158.13 + 15.55 = 173.68 (higher-discount store LOSES on total);
mara_stores 125.04, 0% verified (DESCONTO20 min 200 unmet; CASA20 /
JOGO20 category-gated; SMART5 first-purchase + category-gated) +
20.00 = 145.04 — unique min catalog price AND verified min-total.
`AUDIO40` is gate-rejected for this electronics product. Verified
winner: `mara_stores`, committed without a coupon. Synthetic
mara-threshold cases were re-based so predicted == verified-min
while the boundary mutants still flip the derivation; new skippers
pin predicted-mismatch and tied-min-price products.

Prompt (`prompts.py`, ranking block before the worked example; PT
bullet remains last; few-shot penultimate ≤12-line pin intact):

- Anti-unverified-coupon rule (PT): "Cupom do agregador é público e
  NÃO confirmado: commite SOMENTE cupom confirmado pelo endpoint
  exato (best_coupon retornado), ou commite sem cupom quando o exato
  foi bloqueado por orçamento — nunca copie cupom do agregador para
  o commit sem confirmação. Categoria do cupom deve ser compatível
  com a do produto."
- Order rule (PT): call the exact ANTES de shipping nos finalistas
  quando o orçamento permitir exatamente um exato + um frete
  (verify the predicted finalist's coupon before quoting shipping).
- The `budget_reserve` bullet now commits `coupon_code null` (never
  an aggregator-only coupon; exact-confirmed only), preserving its
  pinned substrings.

Tests: root prompt pins for both new rules plus the amended
`coupon_code null` clause (root `tests/` pins kill shared-python
string mutants); SEQ11 offline recomputation incl. predicted-winner,
AUDIO40 category gate, and the feasible-cost assertion (paid
trajectory tools priced from `TOOL_PRICES_USDC` sum to 0.05 ≤ the
0.05 default cap, no aggregator in trajectory); synthetic
predicted-mismatch / tied-price skippers and `_predicted_winner_store`
helper boundaries. No live runs in slice (coordinator deploys and
witnesses SEQ11 within cap).

Gates: duplication-first PASS (0.72%). `./scripts/gates/check.sh`
run 1 FAIL complexity only (CRAP 10.0 in the SEQ11 recomputation
test; loop-back 1: asserts extracted into cc≤4 helpers). Run 2
exit 0: PASS test (4531 passed, 34 skipped), PASS lint, PASS
complexity (874 functions, 0 at/over CRAP 10), PASS deps, PASS
duplication (0.72%), PASS mutation (`survived=0 unchecked=0`, 8103
mutants). QA independent PASS: recomputed `fone-abc` rows
(china 167.55 / libre 173.68 / mara 145.04), predicted == verified
winner `mara_stores`, AUDIO40 category-gated, paid trajectory cost
0.05 ≤ cap, prompt rules/ordering/PT-last confirmed, backend
comparison untouched, diff scope exactly the five allowed files;
focused seq11/prompt-pin probes green (31 + 8 passed).

## 21. Outcome — search relevance: keyword hygiene + relevance tiers (2026-12-15, branch `slice/search-relevance`, base `main`)

Coordinator live evidence (deployed seller search): `name=celular`,
`name=smartphone`, `name=smartfone` and `name=fone` all returned the
identical alphabetical top-10 starting "Amazon Echo Dot..." — the legacy
broad-bucket keyword lists polluted every product in the bucket and the
sort was pure (normalized name, product_id) with no relevance tiers, so a
"smartphone/celular" ask surfaced an alphabetical clip and the model
answered with an iPhone only.

Keyword hygiene (sim-data `catalog.py` only; ids/names/brands/categories/
prices/weights verified byte-identical for all 264 records): a product now
carries only its OWN category's keywords plus genuine synonyms of that
product. `CATEGORY_KEYWORDS["electronics"]` shrinks 27 → 2 generic terms
(`eletronico`, `eletronicos`; the 25 removed terms — celular/smartphone/
tv/console/drone/fone/... — were cross-category vocabulary); `hardware`
shrinks 18 → 13 (audio terms `fone`, `fone de ouvido`, `headphone`,
`headset`, `ouvido` removed). `PRODUCT_EXTRA_KEYWORDS` audited per
product: bucket-label tokens dropped everywhere (`phones` on 8 legacy
phones, `audio` on 9 legacy audio products incl. `fone-xyz`/`fone-abc`,
`gaming_pc` on 6 mice + 3 monitors + 11 gaming chairs, `smart_home` on
2 legacy Echo products) plus the non-synonym `informatica` on mice/
monitors; office mice (Logitech M170, MX Master 3S) keep plain `mouse`
only (gaming mice keep `mouse gamer`); JBL Flip 7 speaker extras corrected
from fone/headphone/headset to `caixa de som`/`speaker`; true earbuds gain
`earbud`/`earbuds`; the two streaming sticks (previously the only legacy
electronics products with no product-type keyword) gain `streaming stick`
(+ `tv` on the Fire TV Stick). Materialization stays the single sorted
union. Counts: materialized keyword tokens 3585 → 2826 (−759), category
lists 122 → 92 tokens, extras 166 → 120 tokens over 59 → 61 entries,
64 of 264 records' keyword sets changed. `fone-xyz` is now exactly
`[eletronico, eletronicos, fone de ouvido, headphone, headset]` (no
celular/smartphone/tv/drone/console) and legacy Echo products no longer
carry `smartphone`.

Relevance tiers (seller `_search_products`): AND matching is unchanged
(`_normalized_name_if_match` and its helpers untouched); matched records
now sort by (tier, normalized name, product_id) with the cap of 10 applied
AFTER the tier sort. Tier is the BEST (minimum) per-param field tier:
name param → 0 name-field substring, 1 brand-field substring, else 2
(category-field/keyword haystack only); brand param → 1 (it matches the
brand field only); category param → 0 exact normalized category, else 2
(keyword-substring fallback). No params → tier 0 for all (pure name order,
legacy unfiltered behavior preserved). `_name_query_tier` +
`_search_relevance_tier` helpers document this precisely. Effect on the
live probes: `name=celular|smartphone|smartfone` now return phone products
only (all 10), `name=fone` leads with the name-hit fones then the audio
block, `category=phones` alone returns tier-0 phones only, and
`name=tv` returns just the Fire TV Stick + 3 TVs. Brand+name
triangulation is unchanged (`smartfone`+Samsung still reaches the legacy
Galaxy A17 tier-2; `Galaxy`+Samsung is all tier-0 name hits, same order
as before).

Prompt (`prompts.py`, inside the existing product_catalog search bullet;
PT last bullet unchanged): category asks must also pass `category=`
explicitly in addition to name/brand — `"celular" -> category="phones"`,
`"fone" -> name="fone" or category="audio"`.

Pins legitimately updated (keyword sets that shrunk): `smart_home` no
longer on legacy Echo `prod_1006el624` and `gaming_pc`/`mouse gamer` no
longer on office mouse `prod_2005hw904` (replaced by absence pins + exact
`fone-xyz` set pin) in `test_catalog_v2_hardening`; `category=smart_home`
now asserts tier-0-only top-10 with both legacy Echo products excluded;
`category=phones`+Samsung now asserts the v2 Samsung phone present and the
legacy Galaxy absent (it lost the `phones` bucket token; still reachable
via `smartfone`+Samsung). Root search-hardening order pins updated for
tiers (`target` name query: name hits before the brand hit; combined
name+brand: tier-0 `p-both` before tier-1 `p-brandonly`).

Ambiguities recorded: (1) the brief's "all top-5 category=phones" for
`celular/smartphone/smartfone` cannot hold literally while the 8 legacy
phones keep their genuine `celular/smartphone/smartfone` extras — all
matches are tier-2 keyword hits sorted alphabetically, so legacy
`Apple iPhone 16e/17` (category `electronics`) interleave at positions
1–2 ahead of v2 phones; the pinned contract is instead: top-10 are phone
products ONLY (v2 `phones` category or the 8 legacy phone ids), zero
non-phones. Changing legacy categories was out of scope (ids/prices/§18
pins frozen). (2) `name=fone` substring-matches the `smartfone` keyword,
so legacy iPhones appear at positions 9–10 of the fone results (tier-2,
after the name-hit fones and the audio block); substring semantics are
frozen (§18 mid-word pins), left unchanged.

Gates: duplication-first PASS (0.7%). `./scripts/gates/check.sh` run 1
FAIL complexity (CRAP 11 in `_search_relevance_tier`; loop-back 1:
split into `_name_query_tier`, CRAP 5/7) + mutation `survived=4` all in
new code (loop-back 1: missing-field `or "XXXX"` fallback mutants killed
by direct tier pins with absent name/brand/category, and the
brand-param-dropped call-site mutant killed by an ordering pin where the
brand param supplies the best tier). Run 2 exit 0: PASS test, PASS lint,
PASS complexity (877 functions, 0 at/over CRAP 10), PASS deps, PASS
duplication, PASS mutation (`survived=0 unchecked=0`, 8205 mutants;
3 pre-existing timeouts ignored). No live runs/reseed in slice
(coordinator regenerates the snapshot, reseeds, deploys, and witnesses
the live searches). Scope: `packages/sim-data/**`, `apps/seller-api/**`,
`prompts.py`, `tests/**`, this note.

## 22. Outcome — catalog dedupe: one variant per phone model, iPhone cluster collapsed (2026-12-15, branch `slice/catalog-dedupe`, base main `c0535a6`)

Human spec (frozen for this slice): kill storage/capacity variants —
keep ONE variant per base model, especially phones; collapse the
very-close iPhone 16/17/17e cluster to ONE model. Goal (offline
SimData search): `name=smartphone` top-10 spans >=5 brands;
`name=fone` top-10 is not dominated by iPhone storage clones.
No live run, no reseed in this slice.

### Rules (production, `packages/sim-data/src/sim_data/catalog.py`)

- **Generation-level storage dedupe (phones bucket only):**
  `_append_v2_bucket(..., dedupe_storage_variants=True)` enumerates
  every candidate of a line exactly as before (same seq allocation
  including the `target=34` cutoff, same ids, store rotation and
  derived prices), then emits only the representative: minimum by
  `(SHA-256(product_id).hexdigest(), product_id)` — seeded by the
  product_id string itself, deterministic, not dict order. The flag
  defaults to `False`, so every other bucket (and all pre-existing
  direct-call tests) keeps byte-identical generation. Other buckets'
  color/edition variants are untouched (conservative storage-only
  scope).
- **Close-cluster collapse (all categories, after v2 generation,
  before keyword materialization):** `_collapse_close_clusters()`
  groups by `(brand.casefold(), base-model/cluster key)` where the
  base key is the casefolded name with ONE trailing capacity token
  stripped (`\s+\d+(?:\.\d+)?(?:gb|tb)$`); the named iPhone cluster
  maps Apple-brand iPhone-generation names (16e/17/17e) to key
  `"iphone"`, EXCLUDING accessories whose name contains `case`/`capa`
  (an iPhone case is not a phone). Per group the same seeded
  SHA-256-min representative survives; the rest are deleted.
  Conservative by construction: Galaxy S25 vs S25 FE, Galaxy
  A07/A17/A27/A57 and Moto G55/G85 differ by more than the trailing
  token and stay distinct. The `prod_1011el9w4` keyword extra was
  removed with its catalog entry.

### Representative picks (phones survivors, 11)

| product_id | name | brand | stores (original seq rotation preserved) |
|---|---|---|---|
| prod_5003ph466 | Samsung Galaxy A07 512GB | Samsung | libre_store, mara_stores |
| prod_5004ph603 | Samsung Galaxy A27 128GB | Samsung | china_store, mara_stores |
| prod_5007ph014 | Samsung Galaxy S25 FE 128GB | Samsung | libre_store, mara_stores |
| prod_5010ph425 | Motorola Moto G55 128GB | Motorola | china_store, libre_store |
| prod_5015ph110 | Motorola Moto G85 512GB | Motorola | libre_store, mara_stores |
| prod_5018ph521 | Xiaomi Redmi 15 512GB | Xiaomi | china_store, libre_store |
| prod_5020ph795 | POCO X8 Pro 256GB | POCO | china_store, mara_stores |
| prod_5023ph206 | Realme C75 256GB | Realme | libre_store, mara_stores |
| prod_5027ph754 | Infinix Note 50 512GB | Infinix | libre_store, mara_stores |
| prod_5033ph576 | Asus ROG Phone 9 512GB | Asus | china_store, libre_store, mara_stores |
| prod_5034ph713 | Samsung Galaxy Z Flip 7 128GB | Samsung | china_store, libre_store |

iPhone cluster (16e/17/17e phones): hash-min winner is the legacy
`prod_1004el730` (Apple iPhone 16e 128GB, electronics, libre_store
2839.63) — the only Apple iPhone-generation phone remaining.

### Removed ids (24)

- v2 phone storage losers (23): `prod_5001ph192`, `prod_5002ph329`,
  `prod_5005ph740`, `prod_5006ph877`, `prod_5008ph151`,
  `prod_5009ph288`, `prod_5011ph562`, `prod_5012ph699`,
  `prod_5013ph836`, `prod_5014ph973`, `prod_5016ph247`,
  `prod_5017ph384`, `prod_5019ph658`, `prod_5021ph932`,
  `prod_5022ph069`, `prod_5024ph343`, `prod_5025ph480`,
  `prod_5026ph617`, `prod_5028ph891`, `prod_5029ph028`,
  `prod_5030ph165`, `prod_5031ph302`, `prod_5032ph439`.
  (`prod_5028ph891` was the iPhone 17e storage representative; the
  cluster step then removed it in favour of `prod_1004el730`.)
- Legacy cluster loser (1): `prod_1011el9w4` (Apple iPhone 17 256GB).

`fone-xyz`/`fone-abc` survive byte-identical.

### Counts before/after

| category | before | after |
|---|---|---|
| electronics | 27 | 26 |
| hardware | 26 | 26 |
| furniture | 24 | 24 |
| software | 27 | 27 |
| phones | 34 | 11 |
| audio | 32 | 32 |
| gaming_pc | 34 | 34 |
| smart_home | 30 | 30 |
| accessories | 30 | 30 |
| **total** | **264** | **240** |

Offers 574 → 517 (china_store 190→169, libre_store 194→176,
mara_stores 190→172); store-overlap classes {1: 32, 2: 154→139,
3: 78→69}.

### Offline search verification (seller test client, `build_client`)

`name=smartphone` top-10 — 7 distinct brands, one iPhone:
`prod_1004el730` (Apple), `prod_5033ph576` (Asus),
`prod_5027ph754` (Infinix), `prod_1016el1z6` (Motorola),
`prod_5010ph425` (Motorola), `prod_5015ph110` (Motorola),
`prod_5020ph795` (POCO), `prod_5023ph206` (Realme),
`prod_5003ph466` (Samsung), `prod_1003el263` (Samsung).

`name=fone` top-10: `fone-abc`, `fone-xyz`, `prod_6032au450`,
`prod_6031au313`, `prod_6012au710`, `prod_6011au573`,
`prod_6010au436`, `prod_1021el6j4`, `prod_1004el730`,
`prod_5033ph576` — name-hit fones first, then the audio block;
the single iPhone sits at position 9 (via the `smartfone`
substring leg), so fone results are no longer iPhone-clone
dominated.

### Pins updated

`packages/sim-data/tests/test_catalog.py` (240 total, category/
offer/per-store/overlap counts, `prod_1011el9w4` dropped from the
legacy id set, plus new dedupe tests: an independently reimplemented
no-duplicate-base-model invariant in test code, exact 11-representative
phones list, and fake-catalog helper tests with literal hash winners
for generation dedupe, the default flag, the mid-line target cutoff,
trailing-capacity stripping and the case/capa exclusion);
`tests/test_catalog_v2_hardening.py` (240 / electronics 26 / phones
11, first phone `prod_5003ph466`, derived-price anchor on the
representative, Samsung triangulation id); `tests/test_catalog_v2_mutation_hardening.py`
(RELOAD_ROWS phones rows → the 11 representatives, reload counts,
first-per-bucket phones id `prod_5003ph466`);
`tests/test_per_store_pricing_hardening.py` (sim len 240, totals
517/169/176/172); `tests/test_catalog_search_hardening.py`
(Galaxy+Samsung exact list recomputed — the S25 Case accessories
enter the top-10 — and `prod_1011el9w4` removed from the legacy
phone id set). **Test-pin widening outside the original touch
scope (principal-authorized):** `apps/seller-api/tests/test_catalog_search.py`
expectations only (both Galaxy lists updated to the same recomputed
representatives, exact-list strength kept; no seller production code
changed) — required because the gate suite runs that file against
the deduped catalog.

### Ambiguities recorded

1. **Oracle divergence (intentional):** the shared oracle is
   untouched by design, so `prod_1011el9w4` still exists there
   (its scale-up pins in `tests/test_oracle_scaleup_pins.py` are
   oracle-only and unchanged). Sim-vs-oracle parity is therefore
   pinned over oracle ids minus `{prod_1011el9w4}`, documented in
   `tests/test_per_store_pricing_hardening.py`; a future oracle
   copy-sync slice must drop or retain it explicitly.
2. **Scope is storage-only, phones only:** audio/smart_home color
   variants and gaming_pc/accessories edition variants still
   generate multiple entries per line; the cluster step would only
   collapse them if their names differed solely by a trailing
   capacity token, which they do not.
3. `packages/sim-data/scripts/generate_prices_by_store.py` keeps its
   historical `prod_1011el9w4` anchor row: it is a frozen Plan 60
   snapshot that only prints literals and cannot resurrect the
   catalog entry; left unchanged deliberately.
4. The legacy `prod_1011el9w4` literal remains in `catalog.py` and
   is removed by the cluster step at import (the same code path the
   fake-catalog tests exercise), rather than deleting the literal.

No live runs and no reseed in this slice (the coordinator
regenerates the snapshot, reseeds, deploys, and witnesses the live
searches). Scope: `packages/sim-data/**`, `tests/**`, seller test
expectations only, this note; seller/buyer/shared/oracle production
code and `features/**` untouched.

## 23. Outcome — offer framing reframe + human-freeze tool rename (2026-12-16, branch `slice/offer-framing`)

Human reframe (approved gate): this is not a shopping agent — the
agent finds and presents the best offer; closing the offer records
that decision and is NOT a purchase (no payment to the store);
buying is a later stage, not this agent's job. Model-facing copy in
`SYSTEM_PROMPT`, tool docstrings/returns, the shipping pickup
guidance, `COMMIT_REMINDER`, and progress copy now uses
best-offer / offer-seeking language; after closing, the agent
presents the best offer declaratively and never asks a confirmation
question. Semantics unchanged: triggers, ranking rules (winner =
minimum total), coupon confirmation, budget-reserve rules,
commit-once-before-final-text, and no-commit on price-only /
greeting / clarification / exhausted turns all stay.

Human-freeze amendment (2026-12-16, mechanical only): the closing
tool is renamed everywhere in code, tests, benchmarks, and the
frozen features (`features/001-checkout_flow.feature`,
`004-spend_cap.feature`,
`006-oracle_commit_and_evaluation.feature` — name lines plus a
header comment per file, semantics byte-identical). The earlier
pending rename decision is therefore closed by this freeze.
`get_checkout_context` keeps its name (docstring reframed to user
context only: CEP / shipping method / customer profile). State
trio keys (`product_id` / `locked_store` / `coupon_code`) and the
bare word "commit" (bench terminology) are unchanged. Historical
plan narrative mentioning the old tool name stays as history.

Mutation waiver (2026-12-16, human ruling): the hardender/mutation
stage is explicitly skipped for this slice only, to deliver and
witness live behavior; test/lint/complexity/deps/duplication legs
ran green. Mutation debt is recorded as a follow-up harden slice —
do not treat this waiver as a standing threshold change.


