# desafio-2 — Agente com pagamentos x402 (fase 2)

Agente que decide se vale a pena comprar informação/serviço (x402) dentro de um
teto de consultas, e responde ao usuário com a melhor oferta. Duas partes:
**seller** (API que vende o recurso) e **buyer** (agente com carteira de teste).

Documentação: `docs/README.md` (mapa), `docs/plans/` (planos), `docs/references/`.

---

## Diretivas de agentes de IA adotadas

> Trabalhamos com agentes sob **constituição curta + portões automáticos que o
> agente não contorna**: testes que precisam provar que pegam defeitos
> (*mutation testing*), aceite aprovado por humano **antes** de codar, e revisão
> por quem não escreveu o código, olhando a saída dos portões — não o resumo
> de quem codou. Valores transferem para o agente; cerimônia de processo, não.

Pontos exatos adotados do Uncle Bob, com fontes e o que deliberadamente não
adotamos nos nossos modelos: [`docs/diretivas-adotadas-uncle-bob.md`](docs/diretivas-adotadas-uncle-bob.md)
· decisão travada: [`docs/adr/0005-diretivas-agentes-travadas.md`](docs/adr/0005-diretivas-agentes-travadas.md)
· matriz por modelo: [`docs/plans/11-diretivas-por-modelo.md`](docs/plans/11-diretivas-por-modelo.md).

---

## Estrutura do repositório (monorepo)

```
apps/
  seller-api/   # FastAPI: 3 rotas x402 pagas + GET /ofertas (grátis)
  buyer-api/    # FastAPI: Cognito, agente Strands, BudgetGuard, signer KMS
  web/          # Vite + React: chat, login Cognito, Opções avançadas
infra/          # AWS CDK (TypeScript) — deploy manual apenas
benchmarks/     # run_case unificado, runner de perfis, avaliador determinístico
packages/
  shared-python/# OrderCommit, InvocationState, oracle, ledger, perfis, casos
  sim-data/     # lojas, catálogo, cupons, CEP→distância (fictício)
tests/          # e2e (401 sem token, 202 com invite, fluxo x402)
docs/           # plans, adr, references
scripts/lock.sh # regenera lock files (Python + Node)
```

---

## Primeira clonagem e teste (grader pode seguir este fluxo)

```bash
git clone <repo>
cd desafio-2

# 1. Ambiente Python
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# 2. Variáveis de ambiente (sem segredos)
cp .env.example .env
# edite .env com região, user pool, etc.

# 3. Infra (CDK, deploy manual — CI/CD não faz deploy)
cd infra
npm install
npx cdk bootstrap        # uma vez por conta/região
npx cdk deploy --all     # manual, do terminal
cd ..

# 4. Cognito: convite para o grader (sem signup público)
python scripts/bootstrap_cognito.py --email grader@example.com
# imprime um link/token de convite

# 5. Smoke test
python scripts/smoke_test.py
# (a) POST /tasks sem token -> 401
# (b) POST /tasks com token  -> 202
# (c) GET /ofertas           -> 3 rotas com preços

# 6. Benchmarks (exige credenciais AWS + modelo Strands)
python -m benchmarks.run
```

> **Não deploy via CI/CD.** GitHub Actions pode rodar `lint`, `test`, `build`, `cdk synth`, mas **não** `cdk deploy`. O deploy é sempre manual do terminal (§D.2 do plano 05).

---

## x402 (Base Sepolia)

A seller expõe 3 rotas pagas na trilha **Compras**:

| Rota | Preço | Informação vendida |
|---|---:|---|
| `GET /agregador/cupons` | 0.01 USDC | Cupons públicos por loja |
| `POST /loja/cupons/aplicaveis` | 0.03 USDC | Melhor cupom para carrinho + perfil |
| `POST /entregas/cotacoes` | 0.02 USDC | Frete/prazo para um CEP |

O buyer:
1. Reserva o preço publicado (`TOOL_PRICES_USDC`) via `BudgetGuard` (`BeforeToolCallEvent`).
2. Recebe o `accepts` do vendedor na resposta 402.
3. O **signer KMS** compara `amount/asset/network/recipient` do `accepts` com o reservado e a config do vendedor; só assina se tudo bater.
4. Paga pelo facilitador (CDP, Base Sepolia) e envia `X-PAYMENT`.

O teto de gasto vem do DynamoDB (`task-ledger`, por `task_id`) — nunca de `invocation_state` nem do chat.

---

## Entrega técnica (evidências exigidas pelo desafio)

1. **Ambiente:** repositório clonável, `.env.example`, instruções de `cdk deploy --all` manual.
2. **Integração x402:** 3 rotas pagas retornando 402 com `accepts`; buyer paga em Base Sepolia.
3. **Teste de acesso:** `POST /tasks` sem token → 401; com convite Cognito → 202.
4. **Carteira e orçamento:** `BudgetGuard` bloqueia chamadas pagas quando o teto se esgota; ledger é atômico (`ConditionExpression`).
5. **Viabilidade econômica:** `docs/plans/06-viabilidade-economica.md` (tabela de custos seller/buyer em dois volumes mensais).

---

## Testes

```bash
# Pacotes compartilhados (schemas, oracle, ledger)
cd packages/shared-python && pytest

# Benchmark (exige modelo Strands credenciado)
python -m benchmarks.run   # escreve benchmarks/results.json

# Smoke test contra a stack deployada
python scripts/smoke_test.py
```

---

## Licença

Privado — desafio de estágio.
