# `docs/plans/08-implementacao-restante.md`

O que falta implementar para o repo bater com os specs de `docs/plans/05-repo-improvement-plan.md` e do `README.md`. Cada item lista o módulo, as interfaces a expor, as dependências, o critério de saída e como testar isoladamente antes de integrar.

---

## 1. Estado atual (referência)

Já existem e batem com os docs:

| Módulo | Arquivos | O que já cobre |
|---|---|---|
| `packages/shared-python` | `schemas.py`, `oracle.py`, `ledger.py`, `in_memory_ledger.py`, `profiles.py`, `prompts.py`, `cases.py` | `OrderCommit`, `InvocationState`, `CaseMetadata`, `compute_final_price`, protocolo `Ledger`, `InMemoryLedger`, `PROFILES`, 7 casos, system prompt |
| `apps/seller-api` | `src/main.py` | `GET /ofertas`, 3 rotas x402 (0.01/0.03/0.02), 402 com `accepts`, verificação pluggável |
| `apps/buyer-api` | `agent.py`, `auth.py`, `hooks.py`, `signer.py`, `tools.py` | `BudgetGuard` hook, `CognitoAuthorizer`, KMS signer, `commit_order`/`get_checkout_context`/`clear_product_lock`, agent factory |
| `benchmarks` | `run.py`, `evaluator.py` | `run_case` unificado, runner 5×N, `FinalPriceEvaluator` |
| `docs/adr` | `0001–0004.md` | Quatro ADRs |

---

## 2. Módulos faltantes (ordem sugerida, desacoplada)

### 2.1 `packages/shared-python` — `DynamoLedger` (real, DynamoDB)

**Por que falta:** só existe `InMemoryLedger`. O spec §C.6 exige ambas as implementações com a mesma interface, e o cap deve ser lido do DynamoDB `task-ledger` por `task_id`, nunca de `invocation_state`.

**Interfaces a expor:**
- `class DynamoLedger(Ledger)` com `set_cap`, `reserve`, `settle`, `remaining` idênticas ao protocolo.
- `set_cap(task_id, cap_usdc)`: `put_item` com `pk=TASK#<task_id>`, atributos `cap_usdc`, `spent_usdc`, `reserved_usdc`, `reservations` (map de `tool_use_id` → amount).
- `reserve(task_id, tool_use_id, amount)`: `update_item` com `ConditionExpression` `spent_usdc + reserved_usdc + :amt <= :cap` e `attribute_not_exists(reservations.#tid)` ou atualização do mapa de reservas. Retorna `(ok, remaining)`.
- `settle(task_id, tool_use_id, success, was_cancelled)`: remove reserva; se sucesso, soma a `spent_usdc`; senão, apenas libera a reserva. Idempotente em `tool_use_id`.
- `remaining(task_id)`: `cap_usdc - spent_usdc - reserved_usdc`.

**Dependências:** `boto3`, tabela `task-ledger` (nome via env `DYNAMODB_TASK_LEDGER_TABLE`).

**Critério de saída:** testes unitários passam com `moto` mockando DynamoDB; concorrência de `reserve` serializada pela `ConditionExpression`; `settle` idempotente.

**Como testar isoladamente:** `pytest packages/shared-python/tests/test_dynamo_ledger.py` com `moto.mock_aws`, sem AWS real, sem credenciais.

---

### 2.2 `apps/buyer-api` — app FastAPI e rotas de task

**Por que falta:** não há `main.py` nem rotas. O teste de acesso do desafio (401 sem token, 202 com convite, tarefa em execução) não pode rodar.

**Interfaces a expor:**
- `POST /tasks` (Cognito-protegido): recebe `cep`, `shipping_method`, `customer_profile`, `task_cap_usdc`; cria registro em `task-ledger` com cap; devolve `task_id` (202). Sem token → 401.
- `PATCH /tasks/{task_id}/cap` (Cognito-protegido): atualiza o cap da tarefa no `task-ledger` (só o backend controla o teto).
- `POST /tasks/{task_id}/run` (Cognito-protegido): constrói `InvocationState` (CEP/shipping do DynamoDB `user-settings` ou do request), injeta no agent, executa `run_case`-like com `BudgetGuard` + ledger, devolve resultado e `spend_usdc`.
- `GET /ofertas` proxy (opcional, sem auth): encaminha para o seller-api.

**Dependências:** `fastapi`, `uvicorn`, `boto3` (DynamoDB `user-settings` + `task-ledger`), `desafio-shared-python`, `desafio-sim-data`, `buyer-api` hooks/signer/agent.

**Critério de saída:** `scripts/smoke_test.py` passa: (a) `POST /tasks` sem token → 401; (b) com token de convidado → 202; (c) `GET /ofertas` → 3 rotas com preços.

**Decisão aberta (reconciliar com o plano 10):** o plano 10 expõe o fluxo por sessão (`POST /sessions`, `POST /sessions/:id/messages`, `GET /sessions/:id/trace`), enquanto este plano expõe tarefas (`POST /tasks`, `PATCH /tasks/{id}/cap`, `POST /tasks/{id}/run`). Os dois cobrem a mesma superfície ("route that initiates a task" Cognito-gatada, 401 sem token, trace de compras) com nomes de recurso diferentes. Escolher um contrato único antes de implementar `apps/buyer-api/main.py`.

**Como testar isoladamente:** `pytest apps/buyer-api/tests/test_api.py` com `TestClient` (FastAPI) e `CognitoAuthorizer` com `verify_fn` fake; ledger com `InMemoryLedger` (não precisa de AWS).

---

### 2.3 `apps/buyer-api` — ferramentas pagas com cliente x402

**Por que falta:** `PROFILES` estão todas vazias `[]` em `profiles.py`. O agente não pode chamar as 3 ferramentas pagas nem interagir com o seller via x402.

**Interfaces a expor:**
- `agregador_cupons(tool_context, product_id, limit)` → chama `GET /agregador/cupons` do seller com `X-PAYMENT`.
- `loja_cupons_aplicaveis(tool_context, store, cart, customer_profile)` → chama `POST /loja/cupons/aplicaveis`.
- `entregas_cotacoes(tool_context, store, cep, cart)` → chama `POST /entregas/cotacoes`.
- Cada uma: lê preço publicado de `TOOL_PRICES_USDC`, pede reserva ao `BudgetGuard` (via hook), recebe 402 `accepts` do seller, `Signer.verify_accepts` compara `amount/asset/network/recipient`, `KMS.sign`, envia `X-PAYMENT`, devolve o recurso.

**Dependências:** `x402`, `boto3` (KMS), `httpx` ou `requests` (chamar seller), `SELLER_API_BASE_URL` via env.

**Critério de saída:** cada ferramenta paga é invocável com mock do seller; `price_mismatch` é lançado quando o `accepts` diverge; reserva é liberada se o pagamento falhar.

**Como testar isoladamente:** `pytest apps/buyer-api/tests/test_paid_tools.py` com `httpx.MockTransport` ou `responses` mockando o seller; `Signer` com `kms_client` fake; ledger em memória.

---

### 2.4 `apps/web` — implementação real (chat, login, Opções avançadas)

**Por que falta:** `App.tsx` é placeholder. Não há chat, Cognito login, sidebar com checkboxes de `first_purchase` por loja, nem injeção em `invocation_state`.

**Interfaces a expor:**
- Página de login via Cognito Hosted UI (não signup público).
- Chat: enviar mensagem, ver resposta do agente, ver `spend_usdc` total da tarefa.
- "Opções avançadas": definir `task_cap_usdc` (0 desativa compras), `cep`, `shipping_method` (pickup/standard/express).
- Sidebar: checkboxes de `first_purchase` por loja (`china_store`, `tienda_libre`, `lojas_mara`); gravados em DynamoDB `user-settings` via buyer-api; injetados em `invocation_state.customer_profile` a cada chamada de chat.
- **Fluxo completo de sessão/pré-voo/tarefa/resultado** (máquina de estados, `input_required`, `begin_task`, `commit_result`, widget, trace) está especificado em `docs/plans/10-plano-session-task-result-flow.md`. O web UI implementa esse fluxo; o contrato de rotas (`POST /sessions` vs `POST /tasks`) precisa ser reconciliado antes da implementação — ver decisão aberta abaixo.

**Dependências:** `vite`, `react`, `amazon-cognito-identity-js`, `axios`, buyer-api URL via env.

**Critério de saída:** usuário logado inicia tarefa, vê commit e spend; sidebar persiste perfil; comprador não autenticado não acessa rotas de task.

**Como testar isoladamente:** `npm run build` no `apps/web`; testes de componente com Vitest/React Testing Library (quando adicionados); não depende de AWS para build.

---

### 2.5 `infra` — stacks CDK reais

**Por que falta:** `main.ts` é placeholder. Não há ECS Fargate, ALB, API Gateway com Cognito authorizer, Cognito user pool, DynamoDB tabelas, KMS chave, Secrets Manager.

**Interfaces a expor (stacks):**
- `SellerApiStack`: ECS Fargate (ou Lambda + API Gateway) para `apps/seller-api`, público, sem Cognito.
- `BuyerApiStack`: ECS Fargate + ALB + API Gateway com Cognito authorizer em `POST /tasks`, `PATCH /tasks/{id}/cap`, `POST /tasks/{id}/run`.
- `WebStack`: S3 + CloudFront para `apps/web`.
- `CognitoStack`: User Pool com `admin_create_user_only = true` (sem signup público).
- `DynamoDBStack`: tabelas `user-settings` (pk `user_id`) e `task-ledger` (pk `task_id`).
- `KMSStack`: chave assimétrica `ECC_SECG_P256K1`, `SIGN_VERIFY`; key policy permite `kms:Sign` apenas à role `buyer-payment`.
- `SecretsManagerStack`: `SELLER_ADDRESS`, facilitator API key, CDP credentials (nunca em env vars nem Git).

**Dependências:** `aws-cdk-lib`, `constructs`, `typescript`.

**Critério de saída:** `npx cdk deploy --all` a partir de clone limpo sobe uma stack funcional; `cdk synth` não falha; outputs incluem URLs da seller-api e buyer-api.

**Como testar isoladamente:** `cd infra && npx cdk synth` (sem deploy, sem credenciais); validação de template com `cdk diff` contra vazio.

---

### 2.6 `scripts` — `bootstrap_cognito.py` e `smoke_test.py`

**Por que falta:** citados no README §D.3 e plano 05 §F passo 8, mas não existem.

**Interfaces a expor:**
- `scripts/bootstrap_cognito.py --email <email>`: cria usuário convidado no Cognito (`admin_create_user`), imprime link/token de convite.
- `scripts/smoke_test.py`: (a) `POST /tasks` sem token → 401; (b) com token de convidado → 202; (c) `GET /ofertas` → 3 rotas com preços.

**Dependências:** `boto3` (Cognito), `requests`/`httpx` (HTTP), env com URLs e IDs do Cognito.

**Critério de saída:** grader consegue seguir o fluxo do README do clone limpo até o smoke test passar.

**Como testar isoladamente:** rodar contra stack já deployada; `smoke_test.py` usa `InMemoryLedger`? Não — testa a API real, então requer stack. Pode ser executado com `--base-url` para apontar a localhost em testes de contrato.

---

### 2.7 `docs/plans/06-viabilidade-economica.md`

**Por que falta:** referenciado pelo README e pelo plano 05 §G, mas não existe. Obrigatório para a entrega técnica do desafio.

**Conteúdo exigido:** simulação de um endpoint na Base Mainnet; dois volumes mensais; receita, custos, resultado, preço de equilíbrio por consulta; separar custos do seller (liquidação, AWS, dados) dos custos do buyer (consultas, inferência, custódia); citar fontes, região, hipóteses.

---

### 2.8 Lock files e workspaces raiz

**Por que falta:** §E exige dois lock files commitados (`uv.lock` ou `pip-compile` output, `package-lock.json`). Atualmente `.gitignore` ignora `package-lock.json` e não há `uv.lock`. O `pyproject.toml` rai lista `workspaces` apenas para `packages/`, não para `apps/`.

**Ações:**
- Gerar `uv.lock` (ou `requirements.lock`) e commitar.
- Gerar `package-lock.json` e commitar (remover do `.gitignore` ou fazer exceção).
- Ajustar `pyproject.toml` raiz para incluir workspaces dos apps, se aplicável.
- `scripts/lock.sh` já existe; só precisa ser executado e os arquivos commitados.

---

## 3. Critério de saída global

O repo passa a checklist de "Entrega técnica" do desafio:

1. Ambiente clonável, `.env.example`, `cdk deploy --all` manual.
2. 3 rotas pagas retornando 402 com `accepts`; buyer paga em Base Sepolia.
3. `POST /tasks` sem token → 401; com convite → 202.
4. `BudgetGuard` bloqueia chamadas pagas quando o teto se esgota; ledger atômico.
5. Viabilidade econômica em `docs/plans/06-viabilidade-economica.md`.

---

## 4. Princípio de isolamento (antes de integrar)

Cada módulo acima deve ser testável **isoladamente**, sem depender de todos os outros estarem prontos:

- `shared-python`: só `pytest`, `moto` (para `DynamoLedger`).
- `seller-api`: `TestClient` ou `httpx` com mock de verificação de pagamento.
- `buyer-api` hooks/signer/tools: `InMemoryLedger`, `kms_client` fake, `verify_fn` fake.
- `buyer-api` API: `TestClient` + `InMemoryLedger` + `CognitoAuthorizer` com `verify_fn` fake.
- `web`: `npm run build`, testes de componente com mock de API.
- `infra`: `cdk synth` apenas.

Isso permite pegar erros de interface (schemas, assinaturas, nomes de evento do Strands, shape do `accepts`) cedo, módulo por módulo.
