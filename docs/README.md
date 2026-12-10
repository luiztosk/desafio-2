# Documentação — desafio-2

Mapa dos documentos coletados nesta fase. Conteúdo não alterado, apenas reorganizado.

## 1. Especificação do desafio (não modificar)

- `DONT-MODIFY-desafio-agentic-payments-x402.md` — enunciado original, trilhas e endpoints pagos (x402). Mantido fora desta pasta por não ser reorganizável.

## 2. Planos de implementação (`docs/plans/`)

| Arquivo | Conteúdo | Status |
|---|---|---|
| `01-fluxo-premissas.md` | Lojas, premissas de cupom/frete/CEP e fluxo do agente (formulario → consulta → oferta → fork loja específica) | Rascunho |
| `02-estado-cep-agente.md` | Separação de camadas: CEP via DynamoDB → `invocation_state`; `product_id` lock via `agent.state`; novo sessão vs. `clear_product_lock` | Rascunho |
| `03-hooks-limite-gasto.md` | `BudgetGuard` HookProvider: quota por invocação, teto de gasto por tarefa via ledger DynamoDB, `BeforeToolCallEvent`/`AfterToolCallEvent`, x402 signer como gate criptográfico | Rascunho |
| `04-benchmark-avaliacao.md` | `show_result` tool, `FinalPriceEvaluator` determinístico, casos `Case`, `Experiment` por perfis de ferramentas, runner de benchmark | Rascunho |
| `05-repo-improvement-plan.md` | Resolução consolidada de conflitos e gaps; especificações canônicas (C.1–C.13), implantação AWS, ordem de implementação, ADRs | Canônico |
| `06-viabilidade-economica.md` | Simulação de custos/receita na Base Mainnet (dois volumes mensais, equilíbrio) | Ausente — a criar |
| `07-webui-perfil-cliente.md` | Web UI: chat, Cognito login, Opções avançadas, menu lateral com checkboxes de `first_purchase` por loja gravados no DynamoDB e injetados em `invocation_state` | Rascunho |
| `08-implementacao-restante.md` | Módulos faltantes para bater com os specs: DynamoLedger, app FastAPI do buyer, ferramentas pagas x402, web UI real, infra CDK, scripts, lock files | Plano de implementação |
| `09-plano-de-testes.md` | Testes isolados por módulo (unit + contract), mocks de AWS/seller/KMS/Cognito, critérios de passagem | Plano de testes |
| `10-plano-session-task-result-flow.md` | Fluxo Session → Preflight → Task → `commit_result()`; side menu, chat panel, result widget, trace | Rascunho |
| `11-diretivas-por-modelo.md` | Diretivas Uncle Bob por modelo (Nemotron 3.5 Super, Qwen 3.6 35B local, Muse Ember 1.1, MiniMax M3.1 Flash): matriz manter/apertar/relaxar, armadilhas de nomenclatura, protocolo A/B local | Levantamento (2026-12-10) |
| `12-remodelagem-diretivas.md` | Remodelagem do repo sob a ADR 0005: fases gateadas (portões pinados → aceite congelado → papéis → remodel por implantável → A/B local) | Ativo — fase 0 feita |

## 3. Referências (`docs/references/`)

- `oraculos-teste.md` — base bibliográfica do conceito de test oracle (Turing, Howden, Weyuker) e guias de avaliação de agentes de IA.
- `uncle-bob-diretivas-agentes-ia.md` — o que Robert C. Martin ("Uncle Bob") diz sobre diretivas de código/arquitetura para agentes de IA: constituição curta + portões determinísticos, values-not-disciplines, separação autor/revisor; tabela de evidência com fontes primárias 2026.
- `diretivas-adotadas-uncle-bob.md` (em `docs/`) — versão legível dos pontos exatos adotados a partir dele, com links; é o documento citado/linkado no `README.md` principal.

## Convenção sugerida

- Novos planos entram em `docs/plans/` com prefixo numérico (`05-...`) para manter a ordem de leitura.
- Decisões tomadas com base nestes planos podem ser registradas como ADRs curtos em `docs/adr/` (criar quando houver a primeira decisão formal).
- Não editar `DONT-MODIFY-desafio-agentic-payments-x402.md`.
