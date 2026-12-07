# `docs/plans/09-plano-de-testes.md`

Plano exclusivamente de testes. O objetivo é rodar **cada módulo isoladamente**, testando suas interfaces e contratos, antes de integrar todos. Isso isola erros individuais (schemas, assinaturas, shape do `accepts`, eventos do Strands, `ConditionExpression`) em vez de debugar uma stack inteira.

---

## 1. Filosofia

- **Unit primeiro:** cada módulo tem seus próprios testes, sem depender de outros módulos estarem prontos.
- **Mocks em vez de AWS real:** `moto` para DynamoDB, `verify_fn`/`kms_client` fakes para Cognito/KMS, `httpx`/`responses` mock para o seller. Nenhum teste de unidade requer credenciais AWS.
- **Contratos explícitos:** pydantic valida schemas (`OrderCommit`, `InvocationState`, `CaseMetadata`, saída do `accepts`). Se a interface mudar, o teste quebra imediatamente no módulo dono dela.
- **Camadas:** unit (isolado) → contract (dois módulos com stubs) → integration (dois módulos reais) → e2e (stack deployada). Só a camada e2e precisa de AWS.

---

## 2. Estrutura de diretórios de teste

```
tests/                  # e2e (requer stack deployada)
  test_access.py        # 401 sem token, 202 com convite
  test_x402_happy.py    # fluxo de pagamento completo
packages/
  shared-python/
    tests/
      test_schemas.py          # pydantic validação, rejeita chaves desconhecidas
      test_oracle.py           # compute_final_price com entradas conhecidas
      test_ledger_inmemory.py  # reserve/settle/idempotência/remaining
      test_ledger_dynamo.py    # com moto (DynamoDB mockado)
      test_profiles.py         # PROFILES bem formados
      test_cases.py            # CaseMetadata validação, 7 casos mapeados
  sim-data/
    tests/
      test_catalog.py
      test_coupons.py
      test_shipping.py
apps/
  seller-api/
    tests/
      test_ofertas.py          # GET /ofertas retorna 3 rotas + preços
      test_402_response.py     # 402 com accepts, shape correto
      test_payment_verify.py   # verificação pluggável (default aceita não-vazio)
  buyer-api/
    tests/
      test_hooks.py            # BudgetGuard: quota, reserve, bloqueio, settle/release
      test_signer.py           # verify_accepts, price_mismatch, amount/asset/network/recipient
      test_tools.py            # commit_order, get_checkout_context, clear_product_lock
      test_agent.py            # build_agent, invocation_state_for
      test_api.py              # TestClient: POST /tasks 401/202, PATCH cap, POST /run
      test_paid_tools.py       # ferramentas pagas com seller mockado
  web/
    tests/                     # componentes React com Vitest/RTL (quando houver UI)
infra/
    # nenhum teste de unidade; validado com `cdk synth`
scripts/
    tests/
      test_smoke.py            # smoke_test com --base-url localhost (sem stack real)
```

---

## 3. Testes por módulo (detalhado)

### 3.1 `packages/shared-python`

**`test_schemas.py`**
- `OrderCommit` aceita `store`, `product_id`, `coupon_code` (opcional); rejeita `shipping_method`, `cep`, campos de preço.
- `InvocationState` exige `user_id`, `task_id`; aceita `user_cep`, `shipping_method`, `customer_profile`, `usage_limits`.
- `CaseMetadata` rejeita chaves desconhecidas (`model_validator`); `decision_driver` limitado aos 5 valores.
- `RunResult` exige todos os campos de saída de `run_case`.

**`test_oracle.py`**
- `compute_final_price` com catálogo conhecido:
  - `fone-xyz` (R$ 200,00) sem cupom, pickup → 200,00.
  - `fone-xyz` + `PRIMEIRA30` em `tienda_libre` com `first_purchase: ["tienda_libre"]` → 180,00.
  - `fone-xyz` + `PRIMEIRA30` sem first_purchase → desconto não aplica → 200,00.
  - `tienda_libre` standard → +8,00 de frete.
  - `lojas_mara` standard com produto R$ 200 → frete grátis (≥ R$150).
- `coupon_applies` valida store, `first_purchase_only`, `min_total`.
- `cart_weight` retorna peso do produto.

**`test_ledger_inmemory.py`**
- `reserve` dentro do cap retorna `(True, remaining)`.
- `reserve` que excede o cap retorna `(False, remaining)`.
- idempotência: mesmo `tool_use_id` reserva apenas uma vez.
- `settle(success=True)` soma a `spent_usdc` e libera reserva.
- `settle(success=False)` libera reserva sem cobrar.
- `settle` idempotente: chamar duas vezes com mesmo `tool_use_id` não duplica.
- `remaining = cap - spent - reserved`.
- concorrência simulada com `threading.Lock`.

**`test_ledger_dynamo.py`** (com `moto.mock_aws`)
- Cria tabela `task-ledger` com pk `task_id`.
- `set_cap` escreve item; `reserve` usa `ConditionExpression` `spent + reserved + :amt <= :cap`.
- Duas reservas concorrentes que somam acima do cap: uma é rejeitada.
- `settle` idempotente.
- `remaining` reflete estado após settle.

**`test_profiles.py`**
- `PROFILES` tem as 5 chaves (`public_only`, `plus_aggregator`, `plus_applicable`, `plus_shipping`, `all`).
- Cada perfil é uma lista (vazia ou com callables).

**`test_cases.py`**
- Os 7 casos de `CASES` carregam com `CaseMetadata` válida.
- `store_scenario` é um dos 3 valores do plano 01.
- `decision_driver` é um dos 5 valores fechados.
- `EXPECTED_COMMITS` tem commit para cada caso.

### 3.2 `packages/sim-data`

- `CATALOG`, `COUPON_DB`, `STORE_PROFILES`, `SHIPPING_TABLE`, `CEP_DISTANCE_KM` carregam e têm chaves esperadas.
- Preços e pesos consistentes com o oráculo (`packages/shared-python`).

### 3.3 `apps/seller-api`

**`test_ofertas.py`**
- `GET /ofertas` retorna 200 com 3 rotas, preços 0.01/0.03/0.02, `currency=USDC`, `network=eip155:8453`, `seller`.

**`test_402_response.py`**
- Chamada paga sem `X-PAYMENT` retorna 402.
- Body da 402 tem `x402_version=2`, `error="Payment required"`, `accepts` com `scheme=exact`, `network`, `asset=USDC`, `amount`, `pay_to`.
- Chamada paga com `X-PAYMENT` válido (verificação default) retorna o recurso.

**`test_payment_verify.py`**
- `PaymentVerifier` default aceita payload não-vazio; rejeita `None`/vazio.
- `verify_fn` custom pode ser injetado para testar recusa.

### 3.4 `apps/buyer-api`

**`test_hooks.py`** (`BudgetGuard`)
- `check_quota` cancela quando `remaining_credits <= 0`.
- `check_and_reserve` reserva preço publicado para ferramentas pagas; ignora ferramentas gratuitas.
- `check_and_reserve` cancela quando o ledger retorna `ok=False` (cap esgotado).
- `settle_or_release` chama `settle(success=True)` quando a call termina sem exceção e não foi cancelada.
- `settle_or_release` chama `settle(success=False, was_cancelled=True)` quando `duration is None` (cancelado).
- Cap nunca lido de `invocation_state` ou args do chat; sempre do ledger por `task_id`.

**`test_signer.py`** (`Signer`)
- `verify_accepts` aceita quando `amount/asset/network/payTo` batem com o reservado e o config.
- `verify_accepts` lança `PriceMismatchError` quando `amount` diverge (price drift).
- `verify_accepts` lança `PriceMismatchError` quando `asset != USDC`.
- `verify_accepts` lança `PriceMismatchError` quando `network != eip155:8453`.
- `verify_accepts` lança `PriceMismatchError` quando `payTo != SELLER_ADDRESS`.
- `sign_payment_payload` com `kms_client` fake retorna assinatura hex; não chama AWS real.
- `build_x402_header` encadeia `verify_accepts` → montagem do payload → assinatura.

**`test_tools.py`**
- `get_checkout_context` lê `cep`, `shipping_method`, `customer_profile` do `invocation_state`; não escreve.
- `get_checkout_context` retorna erro quando `cep` é None.
- `commit_order` grava `product_id`, `locked_store`, `coupon_code` no `agent.state`; não grava preços nem frete.
- `clear_product_lock` zera os três campos.

**`test_agent.py`**
- `build_agent` monta `Agent` com `get_checkout_context`, `commit_order`, `clear_product_lock`, perfil de tools, `SYSTEM_PROMPT`, `BudgetGuard(ledger)`.
- `invocation_state_for` produz dicionário compatível com `InvocationState` (chaves: `user_id`, `task_id`, `user_cep`, `shipping_method`, `customer_profile`, `usage_limits`).

**`test_api.py`** (FastAPI `TestClient`, sem AWS)
- `POST /tasks` sem `Authorization` → 401.
- `POST /tasks` com token inválido → 401.
- `POST /tasks` com `verify_fn` fake (aceita qualquer token) → 202 e retorna `task_id`.
- `PATCH /tasks/{id}/cap` atualiza o cap no ledger (in memória).
- `POST /tasks/{id}/run` executa o agent com `invocation_state` construída a partir de claims + request.

**`test_paid_tools.py`**
- Ferramenta paga chama o seller via `httpx.MockTransport` (ou `responses`).
- Quando o seller retorna 402, a ferramenta extrai `accepts`, chama `Signer.verify_accepts`, assina com KMS fake e envia `X-PAYMENT`.
- Quando `accepts` diverge do preço publicado, a ferramenta lança `PriceMismatchError` e não paga.
- Quando o pagamento é bem-sucedido, a ferramenta devolve o recurso (cupons, subtotal, opções de frete).
- Reserva é feita antes da chamada e liberada/quitada após (via hook).

### 3.5 `apps/web`

- `npm run build` não falha (TypeScript compila).
- Quando houver componentes: testes com Vitest + React Testing Library mockando chamadas de API (`axios` com `MockAdapter`).
- Login via Cognito Hosted UI é testado apenas na camada e2e.

### 3.6 `infra`

- `cd infra && npx cdk synth` não falha (valida o template CDK sem deploy, sem credenciais).
- `cdk diff` contra estado vazio produz saída esperada (não é um teste automatizado, mas um passo de validação).

### 3.7 `scripts`

**`test_smoke.py`**
- `smoke_test.py` aceita `--base-url` para apontar a `localhost` em testes de contrato.
- (a) `POST /tasks` sem token → 401.
- (b) `POST /tasks` com token fake válido → 202.
- (c) `GET /ofertas` → 3 rotas com preços.
- Não requer stack real quando rodado com mock local.

---

## 4. Como rodar isoladamente

Cada módulo pode ser testado sem os outros:

```bash
# shared-python (apenas pytest + moto)
cd packages/shared-python && pytest

# sim-data
cd packages/sim-data && pytest

# seller-api (apenas pytest, sem seller rodando)
cd apps/seller-api && pytest

# buyer-api (InMemoryLedger, fakes de Cognito/KMS, seller mockado)
cd apps/buyer-api && pytest

# web
cd apps/web && npm run build   # e npm test quando houver testes de componente

# infra (não requer AWS)
cd infra && npx cdk synth

# scripts (com --base-url localhost para contrato)
python scripts/smoke_test.py --base-url http://localhost:8000
```

No root, não há um único `pytest` que rode tudo de uma vez porque os módulos têm ambientes separados (Python vs Node). Cada `pytest` é independente.

---

## 5. Contratos testados entre módulos (camada contract)

Quando dois módulos estiverem prontos, testar a interface entre eles com stubs:

| Contrato | Módulo A | Módulo B | Teste |
|---|---|---|---|
| `InvocationState` shape | `shared-python` | `buyer-api` | `invocation_state_for` produz dicionário válido para `InvocationState(**dict)` |
| `Ledger` protocol | `shared-python` | `buyer-api` hooks | `BudgetGuard` funciona com `InMemoryLedger` e com `DynamoLedger` (moto) |
| Preço publicado vs `accepts` | `seller-api` (`/ofertas`) | `buyer-api` signer | `TOOL_PRICES_USDC` bate com `amount` do `accepts` do seller |
| `OrderCommit` sem preços | `buyer-api` tools | `shared-python` oracle | `commit_order` não inclui preço/frete; `compute_final_price` calcula depois |
| Casos mapeados a lojas | `shared-python` cases | plano 01 | cada `store_scenario` existe em `STORE_PROFILES` |

---

## 6. Critérios de passagem

- Todos os testes de unit passam sem credenciais AWS e sem stack deployada.
- Nenhum teste de unit importa módulos que ainda não existem (evitar acoplamento prematuro).
- Qualquer mudança em schema (`OrderCommit`, `InvocationState`, `CaseMetadata`) quebra o teste correspondente no mesmo módulo — não exige rodar benchmarks ou e2e para descobrir.
- O smoke test de contrato (`test_smoke.py` com `--base-url localhost`) passa contra um buyer-api local com `InMemoryLedger` e `CognitoAuthorizer` fake. Os scripts `scripts/smoke_test.py` e `scripts/bootstrap_cognito.py` referenciados aqui estão planejados em `docs/plans/08-implementacao-restante.md` §2.6 e ainda não existem no repo.

---

## 7. O que este plano NÃO cobre

- Testes e2e contra AWS real (requer `cdk deploy --all` manual, credenciais, KMS, CDP facilitador, Base Sepolia). Ficam em `tests/` e só rodam após a integração completa.
- Testes de performance/carga.
- Testes da UI web além de build e (quando existirem) componentes isolados.
