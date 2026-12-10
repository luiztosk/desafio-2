# 12 — Remodelagem do repo sob as diretivas travadas (ADR 0005)

> Executa `docs/adr/0005-diretivas-agentes-travadas.md` sobre o monorepo da ADR 0004
> (`apps/seller-api`, `apps/buyer-api`, `apps/web`, `infra/`, `packages/shared-python`,
> `packages/sim-data`, `benchmarks/`, `tests/`). Fundamentos:
> `docs/references/uncle-bob-diretivas-agentes-ia.md`; matriz por modelo:
> `docs/plans/11-diretivas-por-modelo.md` (§6 matriz, §8 protocolo A/B, §10 tier pago).
>
> **Regra de avanço:** fase só fecha com portões verdes (comportamento + mutation +
> coverage + CRAP < 10 + dependências, versões pinadas). Portão vermelho = volta
> em loop na mesma fase. Nenhum commit sem solicitação explícita.

## Fase 0 — Governança (✅ feita 2026-12-10)

- [x] Achados Uncle Bob documentados: `docs/references/uncle-bob-diretivas-agentes-ia.md`
- [x] Matriz por modelo + tier pago: `docs/plans/11-diretivas-por-modelo.md`
- [x] Diretivas travadas: `docs/adr/0005-diretivas-agentes-travadas.md` + constituição em `AGENTS.md`
- [x] Este plano de remodelagem criado; `docs/README.md` atualizado

**Portões da fase 0:** inexistência de alteração não-`.md` (exceto esta governança);
`DONT-MODIFY-desafio-agentic-payments-x402.md` intacto. Verificar com `git status --porcelain`.

## Fase 1 — Portões pinados (tooling, antes de tocar lógica)

Objetivo: nenhum código remodelado sem rede determinística demonstrável.

- [ ] Inventário do estado atual por pacote (linguagem, entrypoints de teste/build/lint existentes nos planos 05/08/09)
- [ ] Escolher/pinar ferramentas (decisão registrada no PR/ADR curta se divergir):
  complexidade/CRAP (ex.: radon/xenon ou equivalente pinado), coverage (ex.: coverage.py),
  mutation (ex.: mutmut ou equivalente), duplicação (ex.: jscpd/pylint-duplicate-code),
  dependências (ex.: import-linter com contratos seller/buyer/shared da ADR 0004)
- [ ] Um comando único por portão + um agregado (exit ≠ 0 se qualquer portão falhar);
  versões pinadas em `pyproject.toml`/lockfiles (sem tocar lógica de negócio nesta fase)
- [ ] Baseline registrada: resultado dos portões sobre o código *atual*, sem correção silenciosa

**Exit criteria:** comandos rodam do zero; baseline anexada ao plano; CRAP<10/mutation/coverage
reportados por função/módulo (faltas conhecidas listadas, não escondidas).
**Modelos:** Ember free = principal+workers durante a janela gratuita (ADR 0005 item 7); Nemotron 3.5 Super VL como contraste/baseline pós-janela.

## Fase 2 — Aceite congelado (Gherkin/QA antes da remodelagem)

- [ ] Extrair critérios de aceite dos planos 01–05/09 para features Gherkin versionadas
  (fluxos: formulário→consulta CEP→oferta→fork por loja; teto por invocação/tarefa;
  `commit_order` sem preços — ADR 0001; oracle como única verdade de preço)
- [ ] Humano aprova/congela o conjunto de aceite; mudanças posteriores só via revisão explícita
- [ ] Mapear cada feature → teste(s) executor(es) existentes ou "a criar na fase 4"
      (sem escrever teste e implementação na mesma passada sem portão da fase 1 verde)

**Exit criteria:** suíte de aceite executável (ou esqueleto com pendências nomeadas);
nenhuma feature depende de teste escrito pelo mesmo modelo na mesma sessão que a implementa.

## Fase 3 — Protocolo de papéis (autor/revisor limpos)

- [ ] Procedimento escrito (1 página, em `docs/plans/` ou como apêndice deste): quem planeja,
  quem codifica, quem revisa (contexto limpo, só saída de portão + diff), quem assina;
  como o Ember (principal+workers) entra na janela gratuita e o que muda pós-janela (tier plano 11 §10.4),
  mantendo autor≠revisor (invocações limpas distintas) mesmo com o mesmo modelo nos dois papéis
- [ ] Budgets por tarefa default (steps/tempo/tokens) + regra de escalação p/ humano
      ao estourar ou ao falhar 2 loops de portão na mesma causa
- [ ] Template de handoff entre sessões (resumo explícito: diff, portões, pendências, riscos)

**Exit criteria:** procedimento aprovado; reutilizável nas fases 4–5 sem renegociação.

## Fase 4 — Remodelagem por implantável (ordem de fundação)

Ordem segue dependência (ADR 0004), uma subfase por vez, portões da fase 1 verdes ao fim de cada uma:

1. **`packages/shared-python`** — schemas (`OrderCommit` ADR 0001), `invocation_state`,
   oracle `compute_final_price`, perfis. Fundação de tudo; mutation testing obrigatório aqui.
2. **`packages/sim-data`** — determinismo dos dados simulados (sem flakiness introduzida).
3. **`apps/seller-api`** (rotas pagas x402 dos planos 01/03/08) — contratos de dependência seller↔shared.
4. **`apps/buyer-api`** (sessão/preflight/task/commit do plano 10; hooks de gasto do plano 03) —
   teto congelado por invocação/tarefa como invariante testada.
5. **`apps/web`** (plano 07) — consome contratos; sem lógica de preço no cliente (oracle manda).
6. **`infra/`** (CDK, plano 05 §D) — `cdk synth` como portão; deploy continua manual (ADR 0004).
7. **`benchmarks/` + `tests/`** (planos 04/09) — `FinalPriceEvaluator`, casos, experimentos;
   depois de verdes, harness de A/B da fase 5 vive aqui (ou em `scripts/`).

**Exit criteria por subfase:** aceite da fase 2 correspondente verde, CRAP<10, mutation
sem sobreviventes novos nas linhas tocadas, contratos de dependência respeitados,
diff revisado por papel distinto do autor (fase 3). Dead code removido só com teste pinando comportamento antes/depois.
**Modelos:** roteamento vigente = Ember free principal+workers durante a janela
(autor≠revisor limpo mantido); pós-janela = Nemotron VL principal; Qwen3.6-35B-A3B
p/ tarefas delimitadas offline/fatiadas; tier pago §10.4 sob supervisão — nunca
subfase inteira desacompanhada de portões+revisor limpo.

## Fase 5 — A/B local e só então revisão de limiares

- [ ] Executar protocolo do plano 11 §8 no repo remodelado: mesmo harness pinado,
  tarefas reais, métricas (mutation dos testes gerados, "done" falso, custo/mudança
  mergeável com cache-hit real, loops, adesão lost-in-the-middle)
- [ ] Comparar Nemotron VL × (Ember-free | DS1017 | GLM-5.3F | Haiku-5.5-high | MiniMax)
  × Qwen-local nas tarefas de backup (Ember-free = baseline da janela gratuita;
  demais = candidatos pós-janela); registrar $/task real observado
- [ ] **Só com A/B verde:** propor (via ADR sucessora) relaxar ou apertar limiares
  (CRAP, tamanho, budgets) por modelo. Sem A/B, ADR 0005 continua integral.

**Exit criteria:** relatório A/B anexado; ADR sucessora aceita ou limiares mantidos com justificativa.

## Não-objetivos (travados)

- Não editar `DONT-MODIFY-desafio-agentic-payments-x402.md` em nenhuma fase.
- Não afrouxar CRAP<10, mutation, aceite humano ou separação de papéis por "modelo novo chegou"
  sem fase 5 + ADR sucessora.
- Não migrar de monorepo (ADR 0004) nem introduzir CI com deploy (ADR 0004 §D.2).
- Não commitar sem solicitação explícita; cada fase termina em working tree revisável.

## Riscos abertos

- Expiração da janela gratuita do Ember (fonte pública indicava 2026-12-15; confirmar
  antes de agendar trabalho dependente) — mitigação: tier pago §10.4 já ranqueado.
- Cache-hit imprevisível no tier pago → custo/task real só medido na fase 5.
- Ferramental da fase 1 pode revelar baseline de CRAP/mutation pior que o aceitável
  p/ remodel em fatias grandes → fase 4 fatia mais, não afrouxa portão.
