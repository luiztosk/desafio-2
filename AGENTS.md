# desafio-2

Projeto de agente com pagamentos x402 (fase 2 — desafio-2).

## Diretivas travadas — ADR 0005 (ler antes de codar)

Constituição curta em `docs/adr/0005-diretivas-agentes-travadas.md`; matriz por
modelo em `docs/plans/11-diretivas-por-modelo.md`; fundamentos (Uncle Bob) em
`docs/references/uncle-bob-diretivas-agentes-ia.md`. Resumo operacional:

- **Values, não disciplinas:** outcomes travados; cerimônia de processo em prosa, não.
- **Portões determinísticos pinados são a única verdade:** comportamento + mutation
  + coverage + CRAP < 10 (teto, não 12) + dependências. Falha = volta em loop;
  resumo do modelo nunca substitui saída de portão.
- **Aceite humano congelado antes de codar** (Gherkin/QA); teste do modelo é
  suplemento que precisa matar mutantes, nunca aceite único.
- **Autor ≠ revisor, contexto limpo:** revisor recebe saída de portão, não resumo
  do autor; coder não se autocertifica. Ember free = principal+workers na janela
  gratuita, mas autor≠revisor (invocação limpa) continua valendo.
- **Contexto/budgets:** tarefas fatiadas, resumo explícito entre sessões, caps de
  loop/tempo/steps (Qwen local ~32–64K efetivos; Nemotron adesão ≤256K efetiva).
- **Roteamento/modelos:** janela gratuita → Muse Ember 1.1 principal+workers
  (TPS da oferta free > Nemotron, premissa do usuário) · pós-janela principal
  Nemotron 3.5 Super VL, backup local Qwen3.6-35B-A3B, tier pago do plano 11 §10.4
  (DeepSeek V4.1 Flash-1017 → GLM-5.3-Flash → Haiku 5.5 high → MiniMax M3.1 Flash
  só sob portões+aceite). Relaxar limiar só com A/B local verde + nova ADR.
- **Remodelagem:** fases gateadas do plano 12; fase não avança com portão vermelho.

## Documentação

Todos os documentos coletados ficam em `docs/`. Veja `docs/README.md` para o mapa completo.

- `DONT-MODIFY-desafio-agentic-payments-x402.md` — enunciado do desafio (não editar)
- `docs/plans/` — planos de implementação (fluxo, estado, hooks/gasto, benchmark, diretivas por modelo, remodelagem)
- `docs/references/` — referências bibliográficas (test oracle; Uncle Bob e agentes de IA)
- `docs/adr/` — decisões travadas (0001–0005)

## Regras

- Não modificar `DONT-MODIFY-desafio-agentic-payments-x402.md`.
- Fora das fases do plano 12, alterações só em arquivos `.md` (planejamento).
  Dentro de uma fase do plano 12, código só com os portões da ADR 0005 verdes.
- Nenhum commit sem solicitação explícita.
- Portões verdes ou volta — aceite humano congelado antes de codar.
