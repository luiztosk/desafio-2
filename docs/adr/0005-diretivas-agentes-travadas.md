# ADR 0005 — Diretivas de agentes travadas (constituição curta + portões determinísticos)

**Status:** Aceito (2026-12-10)
**Contexto:** O levantamento em `docs/references/uncle-bob-diretivas-agentes-ia.md`
(tokens/prosa longa perdem força; só valores transferem, disciplinas não) e a matriz
por modelo em `docs/plans/11-diretivas-por-modelo.md` mostram que **nenhum** modelo
em uso — Nemotron 3.5 Super VL (principal fora da janela gratuita), Qwen3.6-35B-A3B
(backup local; o 27B denso não cabe em VRAM), Muse Ember 1.1 (janela gratuita:
principal+workers durante a janela — ver item 7) nem o tier pago do MiniMax
nível Opus pleno) sustenta os relaxamentos de frontier de set/2026 do Uncle Bob
(CRAP 12, funções grandes, "não leia o código", harness single-agent). O repo
(ADR 0004: monorepo `apps/seller-api`, `apps/buyer-api`, `apps/web`, `infra/`,
`packages/shared-python`, `packages/sim-data`) precisa remodelar sem afrouxar valores.
**Decisão:**
1. **Constituição curta e enforced, nunca prosa longa.** `AGENTS.md` é a constituição:
   invariantes no início e repetidos no fim; detalhe mora em ferramentas/portões.
2. **Portões determinísticos pinados são a única verdade:** testes de comportamento
   + mutation testing + coverage + CRAP < 10 (teto, **não** 12) + checks de
   direção de dependência/imports. Versões de harness/ferramentas pinadas; falha
   de portão volta em loop ao coder — resumo do modelo nunca substitui saída de portão.
3. **Aceite humano congelado antes de codar:** critérios Gherkin/QA aprovados por
   humano antes da implementação; testes escritos pelo modelo são suplemento
   (obrigados a matar mutantes), nunca aceite único.
4. **Papéis separados com contexto limpo:** autor ≠ revisor (prompt/worktree/contexto
   distintos); revisor recebe **saída de portão**, não resumo do autor; coder não
   se autocertifica. Durante a janela gratuita o Ember 1.1 pode planejar e
   executar (principal+workers, item 7), mas nunca acumula autor+revisor na mesma
   invocação/contexto: a revisão exige invocação limpa distinta alimentada pela
   saída de portão — o roteamento não relaxa os itens 2–3.
5. **Values-not-disciplines por modelo:** relaxa-se só cerimônia de processo em
   prosa; limiares de resultado seguem a matriz do plano 11 §6 por modelo.
   Qualquer relaxamento de limiar exige A/B local verde (plano 11 §8) + nova ADR.
6. **Contexto e budgets explícitos:** tarefas fatiadas (Qwen local: ~32–64K efetivos
   em Q4/24GB; Nemotron: adesão tratada como ≤256K efetiva), resumo explícito entre
   sessões, caps duros de loop/tempo/steps com escalação p/ humano.
7. **Modelos e roteamento (revisado 2026-12-10):** durante a janela gratuita,
   **Muse Ember 1.1 = principal e workers em tudo** (racional do usuário: a
   oferta *free* entrega TPS maior que o Nemotron — premissa registrada, a
   revalidar contra rate limits reais); esgotada a janela, principal =
   Nemotron 3.5 Super VL, backup local = Qwen3.6-35B-A3B, e tier pago na ordem
   do plano 11 §10.4 (DeepSeek V4.1 Flash-1017 → GLM-5.3-Flash → Haiku 5.5 em
   effort high → MiniMax M3.1 Flash só sob portões+aceite humano).
   Custo efetivo é governado por *cache-hit*, não só preço de lista (plano 11 §10.3).
**Consequências:**
- A remodelagem segue as fases gateadas do plano 12
  (`docs/plans/12-remodelagem-diretivas.md`); nenhuma fase avança com portão vermelho.
- Responsabilidade/sign-off continua humana em todas as fases; nenhum modelo deste
  repo ganha confiança desacompanhada ("revisar por amostragem" + portões).
- Relaxar qualquer item 1–7 exige evidência A/B no próprio repo e ADR sucessora —
  benchmarks públicos, isolados, não autorizam relaxamento.
