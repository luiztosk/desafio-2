# Uncle Bob (Robert C. Martin) — diretivas de código e arquitetura para agentes de IA

> Levantamento documentado em 2026-12-10. Fontes primárias verificadas diretamente
> (`ub-mode/SKILL.md`, podcast Aviator) + revisão independente por agente com contexto
> limpo (sem conversa prévia) + relatos secundários sinalizados como tal.
> Aplicabilidade aos modelos usados neste projeto (Nemotron, Qwen local, Muse Ember,
> MiniMax): ver `docs/plans/11-diretivas-por-modelo.md`.

---

## 1. Veredito

**Sim a diretivas explícitas; não a arquivos longos de regras em prosa como mecanismo de enforcement.**

Martin endossa dar diretivas a agentes, mas o mecanismo primário **não** é um
`AGENTS.md` longo. É uma constituição/skill curta emparelhada com **ferramentas
determinísticas** (testes, CRAP, duplicação, mutation testing, checks de arquitetura)
que o agente não consegue contornar argumentando. Ele trata agentes diferente de
humanos no *processo* (sem laço micro de TDD humano, funções maiores toleráveis),
mas idêntico nos *resultados* (Clean Code / Clean Architecture continuam valendo,
testes precisam testar de verdade, fronteiras precisam se sustentar).

A posição é **time-sensitive**: entre jul/2026 (gauntlet de 5 agentes) e set/2026
(constraints "outgrown", limiares relaxados, harness abandonado), o próprio Martin
relaxou as restrições conforme os modelos melhoraram. Cite datas, não doutrina atemporal.

> ⚠️ Não foi encontrado ensaio longo em `blog.cleancoder.com` dedicado a diretivas
> para agentes. A evidência primária concentra-se em posts no X, nos repos
> `ub-mode`/`swarm-forge` e em podcasts/vídeos de 2026.

## 2. Tabela de evidência

| Afirmação | Fonte | Data | Tipo |
|---|---|---|---|
| `ub-mode` SKILL.md: "Every time you are asked to make a change follow: First Make it Work / Then Make it Right / Follow Practice"; TDD "Write the failing test before you change the code"; Crapper `CRAP < 10`, Dryer duplicação `< 0.8`, Mutator "kill the survivors, delete dead code"; arquitetura: boundary/type discipline, idempotência, "Guard the Context Window" | https://github.com/unclebob/ub-mode (`SKILL.md`) | commit inicial 2026-10-25 | **Verbatim (arquivo de diretiva dele)** |
| SwarmForge six-pack: `specifier → coder → cleaner → architect → hardender → QA`, agentes/worktrees separados; "Configuration establishes topology... the constitution governs the entire project; role prompts assign exclusive artifacts, checks, and handoffs" | https://github.com/unclebob/swarm-forge/blob/six-pack/README.md | 2026 (ativo ago–set/2026) | **Verbatim (docs do repo)** |
| Papel architect: Dependency Rule — módulos de alto nível (longe de I/O) não dependem de baixo nível (perto de I/O); "Add lightweight automated architecture checks... dependency-direction, forbidden-import, import-cycle" | https://raw.githubusercontent.com/unclebob/swarm-forge/six-pack/swarmforge/roles/architect.prompt | 2026 | **Verbatim** |
| Papel QA: "Own final independent verification after the hardender's mutation hardening"; verificar "through the user interface only" | https://raw.githubusercontent.com/unclebob/swarm-forge/six-pack/swarmforge/roles/QA.prompt | 2026 | **Verbatim** |
| Papel coder: "Does Not Own: Do not run language mutation, CRAP, or DRY checks; the cleaner, architect, and hardender own those checks" — mas também "use TDD... First write focused unit tests..." | https://raw.githubusercontent.com/unclebob/swarm-forge/six-pack/swarmforge/roles/coder.prompt | 2026 | **Verbatim** (tensão com post de 30/jul — ver §6) |
| Constituição de engenharia: "Do not invent project-local CRAP, DRY, mutation, or coverage proxies"; "Do not split a one-job module to chase a mutation-site count" | https://raw.githubusercontent.com/unclebob/swarm-forge/main/swarmforge/constitution/articles/engineering.prompt | commits 2026-09-02 | **Verbatim** |
| "My current strategy is to not read any of the code written by my agents... What I do instead is to surround the agents with extreme constraints. Unit tests, gherkin tests, QA procedures, quality metrics, mutation testing, test coverage..." | https://x.com/unclebobmartin/status/2080257779395154409 | 2026-07-23 | **Verbatim (X)** |
| "Messy code slows my agents down. I've seen them wrangle with their own messes without resolution... I constrain the hell out of function sizes, cyclomatic complexity, and test coverage." | https://x.com/unclebobmartin/status/2080279364592119978 | 2026-07-23 | **Verbatim** |
| "I've been pushing very hard on overloading with tests... But just because we can do them doesn't mean we actually should. Lots of times I just use unit tests and crap evaluation." | https://x.com/unclebobmartin/status/2072736888478175413 | 2026-07-02 | **Verbatim** |
| "TDD is a human discipline. I don't expect agents to follow it. I DO expect agents to write unit tests as carefully and comprehensively as a human would, and I ensure that by running coverage, crap, and mutation tests." | https://x.com/unclebobmartin/status/2082850576832905657 | 2026-07-30 | **Verbatim** |
| "Agents read all kinds of left over rule files... If you are not aware of this, it can lead to strange contradictions and confusions." | https://x.com/unclebobmartin/status/2091883431529447444 | 2026-08-24 | **Verbatim** |
| Modelos "completely outgrown" os constraints; CRAP relaxado 4 → 6 → 12; funções pequenas relaxadas (agentes sem limite de memória curta humano); "Reviewing the code isn't very useful anymore"; "only humans can be responsible"; "I'm not going to change anything in any of the fundamental principles in Clean Code... all the rules are still there"; Gherkin como segunda camada de testes revisada por humanos; humano como árbitro final executando/brincando com o sistema | https://www.aviator.co/podcast/uncle-bob-martin-ai-clean-code | 2026-09-24 | **Verbatim via transcrição** (podcast editado; áudio original linkado lá) |
| Valores vs. disciplinas: *"it's probably a mistake to impose a human discipline on an agent. It is not a mistake to impose human values on the agent, but there may be thresholds that we need to change"*; prompts longos tratados como "Pirates of the Caribbean"/"lost in the middle" → aparar prompt + ferramentas determinísticas depois; CRAP humano < 4 vs. agente = 6 (memória curta maior do modelo) | Entrevista com Matt Pocock, ago/2026, resumida em https://victorinollc.com/thinking/impose-values-not-disciplines-on-agents | 2026-09-11 | Secundário (citação direta atribuída; áudio não transcrito aqui) |
| Gauntlet de 5 agentes ~1h vs. ~5 min sem disciplina vs. ~meio dia humano; specs descartáveis (sem arquivo no repo); "Module boundaries still need you" (fronteiras desenhadas pelo humano + checker de dependências) | https://blog.alexrusin.com/uncle-bob-ai-coding-agents/ | 2026-08-20 | **Secundário** (paráfrase; consistente com posts primários, fonte verbatim não localizada) |
| "I don't review the code for the same reason that I don't review the binary generated by the compiler..." | https://noqta.tn/en/blog/disciplined-agentic-engineering-uncle-bob-tdd-ai-2026 | 2026-07-24 | **Secundário** (post original no X não localizado) |
| Humano revisa Gherkin/QA ("sometimes thorough, sometimes spot check"); ninguém revisa unit tests/implementação; teste manual periódico | https://www.explainx.ai/blog/uncle-bob-ai-coding-gauntlet-tests-not-reviews-july-2026 (thread de jul/2026) | 2026-07-23 | **Secundário** (citações do X; coerente com gate de aprovação do SwarmForge) |
| "The greatest danger of using AI agents is to use an undisciplined approach" (Clean AI: Agentic Discipline, com Justin Martin) | https://cleancoders.com/episode/agentic-discipline-1 | 2026-02-24 | Paráfrase da descrição da página |

## 3. Ideias principais

1. **Humanos são lentos demais no nível do código; supervisionar acima dele.**
   O esforço de revisão sai das linhas de implementação e vai para arquitetura,
   estrutura de dependências e comportamento de aceite.
2. **Codificar disciplina como constituição + prompts de papel, enforced por ferramentas.**
   Prosa diz ao agente; CRAP/mutation/coverage/checks de arquitetura *forçam*.
   Os repos dele materializam isso literalmente (`ub-mode`, `swarm-forge`).
3. **Código sujo é problema de throughput para agentes, não estética.**
   Agentes se atrapalham nos próprios emaranhados e falham em resolver; prevenir
   emaranhados (limites de tamanho/complexidade/cobertura) mantém o agente andando.
4. **Testes são portões duplos:** unit tests escritos pelo agente (checados por
   coverage/CRAP/mutation, não por leitura) + critérios de aceite Gherkin e
   procedimentos QA que codificam intenção e são revisados por humano.
5. **Clean Architecture inalterada em princípio:** dependency rule para dentro,
   fronteiras, módulos de alto nível testáveis, I/O empurrado para adapters,
   dividir módulos que misturam trabalhos ("Split a module with more than one job").
   SRP aparece nessa forma; **não** foi encontrada evidência de que ele center OCP
   especificamente para agentes.
6. **Processo ≠ processo humano.** Agentes não precisam executar o laço micro de
   TDD (memória curta maior); resultados e limiares continuam definidos por humanos.
   Funções podem ser maiores que o ótimo humano.
7. **Responsabilidade humana é indelegável.** Agentes são "entirely irresponsible";
   o humano assina no nível do sistema.
8. **Calibrar austeridade por capacidade do modelo e criticidade.**
   Relaxar constraints conforme modelos melhoram e escalar por risco — sobrecarregar
   toda tarefa com todo tipo de teste é explicitamente questionado por ele.

## 4. Respostas às perguntas centrais

### 4.1 Ele endossa diretivas para agentes?
**Sim, mas estruturadas e enforced, não muros de prosa.** `ub-mode` e as
constituições do SwarmForge são exatamente sistemas de diretivas estilo `AGENTS.md`
— curtos, em camadas (constituição > prompt de papel), pareados com portões
determinísticos. Ele adverte que arquivos de regras residuais/contraditórios
confundem agentes ativamente. Agentes são tratados diferente no *workflow*,
idêntico nos *princípios de qualidade*.

### 4.2 Quais constraints ele enfatiza?
Tamanho/complexidade/cobertura de funções; CRAP < 10 (com exceção sensata: um único
`cond`/`case` respondendo uma pergunta pode excedê-lo); duplicação < 0.8; mutation
testing (matar sobreviventes, runs diferencias, nunca editar manifests à mão); aceite
Gherkin + QA end-to-end via UI; checks de direção de dependência / fitness de
arquitetura; boundary discipline ("check data where it enters, inside trust it,
pure business logic"); type discipline ("make illegal states impossible, parse
once"); testar comportamento, não implementação; apagar código morto; nomes claros.
O núcleo operacional de "não confie em código gerado sem testes" existe — mas a
confiança vem de portões, não de leitura.

### 4.3 Diretivas podem ser prejudiciais?
Sim, documentado: sobrecarga de testes ("just because we can... doesn't mean we
should"); arquivos de regras stale/contraditórios; limiares austeros demais
(CRAP 4 abandonado); guardas anti-cargo-cult na constituição dele (não inventar
proxies de métrica, não dividir módulos para caçar contagem de mutantes). A versão
"lost in the middle / Pirate's Code" é secundária. **Não** foi encontrada discussão
verbatim de "hallucinated compliance" como modo de falha nomeado por ele.

### 4.4 Revisor separado com contexto limpo?
**Estruturalmente sim; conceitualmente diferente de "fresh eyes".** O SwarmForge
separa autor de *todos* os checkers por agente, prompt, worktree e contexto: o coder
não pode rodar CRAP/DRY/mutation; cleaner, architect, hardender e um papel QA
independente são donos de cada portão. Mas ele nunca enquadra isso (nas fontes
encontradas) como "o contexto de autoria está enviesado/cego às próprias violações"
— essa justificativa é inferência. No workflow pessoal dele **não há agente-revisor**:
ferramentas determinísticas + revisão humana de Gherkin/QA + teste manual periódico,
com implementação/unit tests revisados por ninguém por design. Até set/2026 ele
abandonou em grande parte o harness multi-agente por diálogo single-agent.

> Leitura prática: separação de *papéis e portões* — sim. Um LLM-revisor separado
> com contexto limpo como princípio ("fresh eyes") — **não evidenciado** como
> argumento dele, embora seja compatível com a estrutura do SwarmForge.

### 4.5 Workflow concreto recomendado
- **`ub-mode`:** *First Make It Work* (preguiça protocol, pensar fundamentos dados
  primeiro, TDD test-first) → *Then Make It Right* (causa-raiz, unidades
  verificáveis, testar comportamento, Crapper/Dryer/Mutator, refatorar) →
  *Practice* (log, guardar janela de contexto, commits pequenos ordenados).
- **SwarmForge six-pack:** specifier → coder → cleaner → architect → hardender → QA,
  com gate de aprovação do operador após o specifier.
- **Loop pessoal (set/2026):** especificar o quê/ferramentas/constraints/limiares,
  observar arquitetura (viewer UML), executar e brincar com o sistema, iterar.

## 5. Ramificações práticas — coding por agente

**Fazer:**
- Escrever constituição curta (fronteiras de arquitetura, padrões proibidos,
  limiares) + ownership por papel; guardar a janela de contexto
- Enforçar toda regra enforçável com ferramenta/gate de CI; rodar em loop até passar
- Exigir unit tests mutation-tested e critérios de aceite aprovados por humano
- Desenhar fronteiras de módulos você mesmo; manter contextos pequenos e tarefas
  verificáveis em unidades pequenas; escalar profundidade de portões por criticidade

**Não fazer:**
- Entregar manual de regras em prosa de 5–10 páginas e torcer
- Empilhar todo tipo de teste em toda tarefa; impor cerimônia micro-TDD humana ou
  limite de funções minúsculas como dogma sobre agentes
- Deixar o agente coder se autocertificar nas métricas que ele mesmo possui
- Inventar métricas-proxy caseiras; tratar testes gerados que passam como prova
  sem evidência de mutation/cobertura

## 6. Ramificações práticas — review

- Separar **o que** é checado de **quem escreveu**: papéis independentes de
  QA/arquitetura/mutation (agente + worktree + prompt diferentes) vencem auto-review
  no mesmo contexto — o swarm dele materializa isso.
- Revisar a **camada de especificação** (Gherkin, procedimentos QA, grafo de
  dependências), não linhas; rigor de spot-check escala com criticidade.
- Portões antes de olhos: falhas de CRAP/DRY/mutation/arquitetura voltam
  automaticamente; leitura humana é exceção (diagnóstico incerto, crítico em
  segurança, bootstrapping de confiança).
- Manter sign-off humano responsável acima do código; nunca delegar responsabilidade
  ao agente.

## 7. Caveats / sensibilidade temporal

- **Mudança rápida em 2026:** jan — modelos melhorando todo mês; abr–jul — gauntlet/
  swarm; 2/jul — sobrecarga de testes questionada; set — constraints "outgrown",
  harness abandonado; 25/out — `ub-mode` recodifica disciplina (incl. redação
  test-first em tensão com o post de 30/jul "não espero que agentes sigam TDD").
  A inconsistência entre prompts (`ub-mode`/coder test-first) e o post no X
  (sem laço micro-TDD esperado) não é reconciliada explicitamente nas fontes —
  provável leitura: "ordem test-first, não cerimônia micro humana".
-   Várias citações canônicas sobrevivem só via blogs secundários (analogia do
  compilador, lost-in-the-middle, tabela de revisão de Gherkin); tratar o status
  verbatim com cautela.
- Contestado: Grady Booch rebate publicamente que métricas perdem vulnerabilidades
  que reconhecimento de padrão pega (secundário, 2026-07-25) — a abordagem dele
  pressupõe portões fortes o bastante para carregar o peso, calibrados por senioridade.
- Pontos fracos da evidência: nenhum ensaio longo primário encontrado; SRP/OCP/nomes
  são herdados de Clean Code/Architecture e codificados em prompts, não argumentados
  para IA especificamente.

## 8. Aplicabilidade aos modelos deste projeto

O calibragem acima foi feita em modelos frontier (Grok/Claude/Codex-class citados
por ele). **Não** transfira os relaxamentos de set/2026 (CRAP 12, funções maiores,
"não leia o código", harness single-agent) automaticamente para modelos menores.
Ver matriz por modelo, armadilhas de nomenclatura e protocolo de falsificação em
`docs/plans/11-diretivas-por-modelo.md`.
