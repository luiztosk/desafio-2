# Diretivas adotadas — o que pegamos do Uncle Bob e por quê

> Versão legível (para avaliadores e futuros colegas) das regras de trabalho com
> agentes de IA deste repo. A decisão formal está em
> [`docs/adr/0005-diretivas-agentes-travadas.md`](adr/0005-diretivas-agentes-travadas.md);
> a evidência completa, com citações e datas, em
> [`docs/references/uncle-bob-diretivas-agentes-ia.md`](references/uncle-bob-diretivas-agentes-ia.md);
> a análise modelo a modelo em [`docs/plans/11-diretivas-por-modelo.md`](plans/11-diretivas-por-modelo.md).

## Em uma frase

> Trabalhamos com agentes sob uma **constituição curta** (este `AGENTS.md`) **mais
> portões automáticos que o agente não consegue contornar**: testes que precisam
> provar que pegam defeitos (*mutation testing*), critérios de aceite aprovados
> por humano **antes** de codar, e revisão por quem **não** escreveu o código,
> olhando a saída dos portões — não o resumo de quem codou.

## De onde veio

Robert C. Martin, o "Uncle Bob" (autor de *Clean Code*), reconstruiu o próprio
fluxo de trabalho em torno de agentes de código ao longo de 2026 e publicou o
método em posts, no repositório [`ub-mode`](https://github.com/unclebob/ub-mode),
no [`swarm-forge`](https://github.com/unclebob/swarm-forge) e em entrevistas
(ex.: [Aviator, set/2026](https://www.aviator.co/podcast/uncle-bob-martin-ai-clean-code)).
Em vez de copiar o método inteiro, lemos as fontes primárias, conferimos o que
vale para os modelos que realmente usamos aqui (Nemotron, Qwen local, Ember,
tier pago barato) e travamos só os pontos que se sustentam neles. A tabela de
evidência, com links e datas, está na referência acima.

## Pontos exatos que adotamos

### 1. Constituição curta, enforcement por ferramenta — não prompt longo

**O que ele diz:** arquivos de regras longos viram "guidelines" que o modelo
segue quando convém; ele aparou o prompt ao mínimo e moveu a cobrança para
ferramentas determinísticas rodando em loop (CRAP, duplicação, mutation) até o
código passar — o `ub-mode` dele é exatamente isso.

**Como aplicamos aqui:** nosso `AGENTS.md` é curto de propósito (invariantes no
início e repetidas no fim). Cada regra que dá para automatizar vira portão
pinado (plano 12, fase 1). Se uma regra só existe em prosa, ela não conta.

### 2. Valores transferem, disciplinas não

**O que ele diz:** impor a um agente o ritual humano (ex.: o ciclo minuto a
minuto do TDD) é erro; impor os *valores* por trás dele, não. Os limiares
precisam ser recalibrados para o trabalhador (o exemplo dele: CRAP mais
tolerante para agentes, que têm memória curta maior que a nossa).

**Como aplicamos aqui:** travamos os *resultados* (testes que matam mutantes,
sem duplicação, dependências na direção certa) e dispensamos a cerimônia em
prosa. Limiar numérico por modelo segue a matriz do plano 11 — e só muda com
teste A/B no próprio repo + nova ADR, nunca por analogia com outro modelo.

### 3. Testes precisam provar que funcionam (mutation testing)

**O que ele diz:** cobertura de testes só diz o que foi *executado*, não o que
foi *testado*. Mutation testing modifica o código de propósito e exige que os
testes quebrem; mutante sobrevivente = teste fraco.

**Como aplicamos aqui:** teste escrito por agente é suplemento, não aceite.
Ele só vale se matar mutantes. "Passou nos testes" sem mutation é evidência
fraca e não fecha fase nenhuma (plano 12).

### 4. Aceite humano antes do código (o humano revisa a intenção, não cada linha)

**O que ele diz:** ele não lê o código dos agentes — seria o gargalo que anula
o ganho — mas revisa pessoalmente os critérios de aceite (Gherkin) e os
roteiros de QA, com rigor proporcional à criticidade, além de teste manual
periódico. A alavanca humana subiu um nível: da linha de código para o
significado de "correto".

**Como aplicamos aqui:** antes de implementar, um humano aprova/congela os
critérios Gherkin/QA (plano 12, fase 2). É essa camada que revisamos linha a
linha; o código é coberto por portões + revisão (§6 abaixo).

### 5. Clean Architecture continua — e o desenho de módulos é humano

**O que ele diz:** princípios de *Clean Code/Clean Architecture* não mudaram
com agentes (dependências apontando para dentro, I/O nas bordas, uma
responsabilidade por módulo). O que ele ainda faz à mão é partir o sistema em
módulos; agentes preenchem as peças dentro de fronteiras já decididas.

**Como aplicamos aqui:** respeitamos os contratos da ADR 0004
(`shared-python` como fundação; `seller` e `buyer` dependendo dela, nunca o
contrário) com checks automáticos de importação/dependência. Nada de deixar o
agente inventar a arquitetura no meio da tarefa.

### 6. Quem escreve não certifica (autor ≠ revisor, contexto limpo)

**O que ele diz:** no `swarm-forge`, cada etapa (codificar, limpar, arquitetar,
endurecer com mutation, QA final) é um agente separado, com prompt e escopo
próprios — o coder inclusive é proibido de rodar os checks que o julgam.

**Como aplicamos aqui:** autor e revisor são invocações/contextos distintos; o
revisor recebe a **saída dos portões e o diff**, nunca o resumo de quem codou
(resumo do autor mascara exatamente os pontos cegos a detectar). O sign-off
final é sempre humano: agente não é responsável pelo que entrega.

### 7. Código limpo é velocidade do agente, não estética

**O que ele diz:** ele viu agentes se perderem no próprio código bagunçado —
mudando uma coisa, quebrando outra, sem resolver — até precisar desembaraçar
à mão. Por isso limita tamanho/complexidade/cobertura *antes*.

**Como aplicamos aqui:** tetos de complexidade (CRAP < 10), sem duplicação,
código morto fora. Não é rigor de estilo: é o que mantém o agente produtivo
nas rodadas seguintes.

### 8. Contexto é recurso escasso; spec de trabalho é descartável, aceite não

**O que ele diz:** regras enterradas no meio de uma janela de contexto longa
perdem força ("lost in the middle"); tarefas estreitas, contextos pequenos e
agentes descartáveis funcionam melhor. E planos gigantes escritos antes
repetem o erro do waterfall: ele mantém specs de trabalho efêmeras.

**Como aplicamos aqui:** tarefas fatiadas, handoff com resumo explícito entre
sessões e budgets duros de loop/tempo/steps. Spec de trabalho pode ser
reescrita; critério de aceite (§4) não — ele é o contrato congelado.

## O que deliberadamente NÃO adotamos (ainda) — e por quê

Em set/2026, com modelos de fronteira, o Uncle Bob relaxou: CRAP até 12,
funções maiores, "não leia o código", e aposentou o harness multi-agente por
diálogo com um único agente. **Não transferimos esses relaxamentos** porque
eles foram calibrados em modelos acima do nosso tier (matriz completa no
plano 11): nenhum modelo em uso aqui — nem o Ember gratuito, nem o tier pago
barato do MiniMax — atingiu o nível de raciocínio dos modelos de referência
dele, e exibem justamente alucinação e deriva de formato que os portões §1/§3
existem para pegar. Relaxar qualquer um desses itens exige A/B verde no
próprio repo + nova ADR (plano 12, fase 5). Não é discordância de princípio:
é calibragem por modelo, seguindo o próprio ponto 2 dele.

## Roteamento atual (quem faz o quê)

- **Enquanto durar a janela gratuita: Muse Ember 1.1 é principal e workers em
  tudo** — decisão registrada (ADR 0005, item 7): a oferta *free* entrega TPS
  maior que o Nemotron (premissa nossa, a revalidar contra limites reais de uso).
  Isso muda velocidade/custo, não as regras: autor≠revisor continua valendo
  (invocações limpas distintas) e portões/aceite/sign-off humanos não relaxam.
- **Esgotada a janela:** principal volta a ser o **Nemotron 3.5 Super VL**;
  **Qwen3.6-35B-A3B** fica como backup local (o irmão denso de 27B não cabe na
  nossa VRAM) para tarefas delimitadas e fatiadas; o tier pago segue a ordem
  do plano 11 §10.4 (DeepSeek V4.1 Flash-1017 → GLM-5.3-Flash → Haiku 5.5 →
  MiniMax M3.1 Flash), sempre sob portões + aceite humano.

## Para conferir

- Decisão travada: [`docs/adr/0005-diretivas-agentes-travadas.md`](adr/0005-diretivas-agentes-travadas.md) · constituição curta: [`AGENTS.md`](../AGENTS.md)
- Evidência primária (citações, datas, o que é verbatim vs. secundário): [`docs/references/uncle-bob-diretivas-agentes-ia.md`](references/uncle-bob-diretivas-agentes-ia.md)
- Matriz por modelo e tier pago: [`docs/plans/11-diretivas-por-modelo.md`](plans/11-diretivas-por-modelo.md)
- Como isso vira execução, fase a fase: [`docs/plans/12-remodelagem-diretivas.md`](plans/12-remodelagem-diretivas.md)
- Fontes dele: [`ub-mode`](https://github.com/unclebob/ub-mode) · [`swarm-forge`](https://github.com/unclebob/swarm-forge) · [Aviator, set/2026](https://www.aviator.co/podcast/uncle-bob-martin-ai-clean-code) · [Clean Coders — Agentic Discipline](https://cleancoders.com/episode/agentic-discipline-1)
