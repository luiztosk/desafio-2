# 11 — Diretivas Uncle Bob por modelo: o que manter / apertar / relaxar

> Complementa `docs/references/uncle-bob-diretivas-agentes-ia.md` (achados sobre
> Robert C. Martin). Levantamento em 2026-12-10: páginas de modelos NVIDIA/Qwen/
> MiniMax/Meta, Artificial Analysis (AA), OpenRouter e catálogo local de modelos
> (`agent_manager_models`, consultado 2026-12-10). Números de benchmark variam por
> harness/versão — nunca compare linhas de tabelas diferentes sem o scaffold.
>
> **Pergunta:** os relaxamentos de frontier do Uncle Bob (set/2026: CRAP 4→6→12,
> funções pequenas relaxadas, "não leia o código", abandonar harness multi-agente)
> se aplicam a Nemotron 3.5 Super (principal), Qwen 3.6 35B (backup local) e,
> opcionalmente, Muse Ember 1.1 / MiniMax M3.1 Flash (supostamente "≥ Opus 4.8")?

## 0. Resposta curta

**Não — para nenhum dos quatro.** Todos estão pelo menos um tier abaixo dos modelos
frontier em que os relaxamentos foram calibrados, e exibem justamente os modos de
falha que os portões existem para pegar (compliance alucinada, drift de formato/
harness, loops multi-step, alucinação). Para estes modelos:

- **Manter sempre:** portões determinísticos (mutation testing em especial),
  specs/aceite revisados por humano, separação autor/revisor com contexto limpo,
  responsabilidade humana no sign-off.
- **Apertar** (vs. regime frontier): placement da constituição, congelamento de
  critérios de aceite, escopo de tarefas, budgets de loop/tempo, pinagem de
  harness/versões de ferramentas.
- **Relaxar só:** cerimônia de processo em prosa (disciplinas humanas narradas),
  limiares absolutos onde o frontier nunca passa no modelo menor (usar
  "sem regressão no diff tocado" em vez de threshold inalcançável) — nunca os
  resultados (values).

As alegações "pelo menos Opus 4.8" para Muse Ember 1.1 e MiniMax M3.1 Flash
**não se sustentam** nos dados públicos (§4, §5). Ember é o tier de eficiência/
subagente da Meta (~70× mais barato que Opus 4.8, que ela mesma compara com Haiku);
M3.1 Flash tem paridade estreita em benchmarks agentic delimitados vs. Opus 5 em
tabela do vendor, com gaps claros em trabalho repo-scale/spec-driven.

---

## 1. ⚠️ Armadilhas de nomenclatura — confirmar o artefato exato antes de calibrar

### 1.1 "Nemotron 3.5 Super" não é (só) um modelo de texto — ✅ CONFIRMADO 2026-12-10: **3.5 Super VL**

> **Resolução (usuário, 2026-12-10): o artefato em uso é o candidato A**
> (`NVIDIA-Nemotron-3.5-Super-VL-120B-A12B`). A análise do §2 vale diretamente.
> Candidatos B/C/D abaixo ficam como registro de desambiguação.

Não existe modelo **text-only** oficialmente chamado "Nemotron 3.5 Super" na org
NVIDIA no Hugging Face em 2026-12-10. Candidatos plausíveis:

| # | Candidato | Identidade | Por que confunde |
|---|---|---|---|
| A ⭐ | **NVIDIA-Nemotron-3.5-Super-VL-120B-A12B** | 120B total / 12B ativos, híbrido Mamba-2/MoE/Attention + visão (C-RADIO), contexto até 1M, OpenMDW-1.1, 2026-10-15 | É o "3.5 Super" oficial; blogs/listings omitem o "VL" (multimodal) |
| B | **NVIDIA-Nemotron-3-Super-120B-A12B** (texto) | 120B/12B LatentMoE+MTP, até 1M, Nemotron Open ML, 2026-03-11 | Confusão 3 vs. 3.5; OpenRouter `nvidia/nemotron-3-super-120b-a12b` |
| C | **NVIDIA-Nemotron-3.5-Bolt-74B-A9B-24GB** | 74B/9B comprimido do A, IQ2 QAT 24GB, até 256K, 2026-10-15 | Derivado local-24GB de A; runtimes locais podem truncar o nome |
| D 🚩 | **Llama-3.3-Nemotron-Super-49B-v1/v1.5** | 49B **denso** Llama-3.3, 128K, dupla licença NVIDIA+Llama, 2025 | GGUFs em LM Studio/Ollama — **não** é da família Nemotron-3; se for este, nada de A/B/C se aplica |

Esta análise (§2) vale para **A, com B/C de contraste**. Se o artefato local for D
ou um quant comunitário sem dados do vendor, tratar como modelo distinto e remedir.

> **Ação:** registrar o nome completo do artefato (card HF / tag Ollama / ID
> OpenRouter) em algum lugar do repo antes de fixar thresholds.

### 1.2 "Qwen 3.6 35B" existe — ✅ CONFIRMADO 2026-12-10: **35B-A3B** (27B denso não cabe em VRAM)

> **Resolução (usuário, 2026-12-10): o backup local é `Qwen3.6-35B-A3B`** —
> o irmão denso 27B, apesar de melhor na tabela do vendor, **não cabe na VRAM**
> disponível. A análise do §3 (MoE 35B/3B, quantizado) é a que vale.

`Qwen3.6-35B-A3B` é oficial (Alibaba/Qwen, 15–16/abr/2026, Apache-2.0): MoE híbrido
35B/3B ativos, 262K nativo (~1,01M YaRN), multimodal, thinking default sem
soft-switch `/think` (novo `preserve_thinking`). Porém a tabela do vendor para o
**Qwen3.6-27B denso** (irmão, 21/abr/2026) mostra SWE-bench Verified **77,2** e
Terminal-Bench 2.0 **59,3** — acima do 35B-A3B (73,4 / 51,5) e empatado com Opus 4.5
no Terminal-Bench. Ollama expõe `qwen3.6:35b` = 35B-A3B (23GB). Confirmar se o
backup é 35B-A3B ou 27B denso muda a calibragem (§3 assume 35B-A3B).

Nota: AA já marcam o 3.6-35B-A3B como deprecated em favor do Qwen4-35B-A3B (dez/2026).
Troca de artefato exige remedição, não herança de thresholds.

### 1.3 Muse Ember 1.1 e MiniMax M3.1 Flash — IDs reais, posicionamento diferente do alegado

- **Muse Ember 1.1:** `meta/muse-ember-1.1:free` no OpenRouter (slug canônico
  `meta/muse-ember-1.1-20261208`, 2026-12-08); também listados via Kilo
  (`Meta: Muse Ember 1.1`, free e pago). Meta **não** o compara com Opus: é
  explicitamente o menor modelo, **subagente sob um planner maior** ("Muse Wonder
  plans, Muse Ember handles the volume"), comparando-se com Claude Haiku 5.5 e
  GPT-6 Luna. Params/arquitetura **não divulgados**. Grátis até 2026-12-15, depois
  US$0,07/US$0,35 por 1M. Reasoning obrigatório (minimal→max, default max).
- **MiniMax M3.1 Flash:** `minimax/minimax-m3.1-flash` (OpenRouter; também via Kilo
  `MiniMax: MiniMax M3.1 Flash`, efforts low→max). ~428B/23B ativos (vendor; HF
  mostra 220B nos safetensors — divergência aberta), MoE multimodal 1M, 2026-10-19.
  "Flash" = tier de eficiência; flagship é o **M4** (66B ativos/2,74T, AA 47,
  2026-12-03). Comparações públicas são vs. **Opus 5**, não 4.8.

Disponibilidade nos catálogos foi confirmada via `agent_manager_models` em
2026-12-10 (Ember 1.1 free/pago; M3.1 Flash com reasoning variants). Disponibilidade
≠ equivalência de tier.

---

## 2. Nemotron 3.5 Super (principal) — candidato A: 3.5 Super VL 120B-A12B

### 2.1 Evidência

| Dimensão | Dado | Fonte/tipo |
|---|---|---|
| Coding (vendor BF16, NeMo Gym reprodutível) | SWE-bench Verified **71,10** · Multilingual 67,72 · Pro 51,78 · Terminal-Bench 2.1 **60,67** · LiveCodeBench v6 **88,22** · GPQA-Diamond 89,52. NVFP4 ≈ BF16 (Δ ≤0,93pt) | Card NVIDIA 2026-10-15 (vendor) |
| Comparadores na tabela do próprio vendor | Qwen3.8-Flash-Next SWE-V 78,7/TB 85,8 · GLM-5.3-Flash 79,1/82,7 · DeepSeek-V4-Flash 75,4/76,8 → A fica **−4 a −8 SWE-V, −22 a −25 TB** | Idem (vendor) |
| Independente (AA) | Intelligence Index **14** (mediana da classe aberta 40–150B = 5) · AA-LCR 69,0% · SciCode 47,8% · FrontierCode-AA 2.0 **6,1%** · TB 4.1 **0,0%** · alucinação (Omniscience) **30,0%** · 81,4K tok/task (verboso) | AA 2026-12-10 (**independente**) |
| Variância de harness (prova de não-comparabilidade) | 3 Super texto: SWE-Bench 60,47 (OpenHands) / 59,20 (OpenCode) / **53,73 (Codex)** — mesmos pesos | Card 3 Super (vendor) |
| Contexto longo | RULER@1M **91,75** (retrieval sintético forte) vs. AA-LCR 69,0% (raciocínio longo real, vs. 75–80 dos comparadores novos). Nenhum estudo lost-in-the-middle de adesão a instruções encontrado | Vendor + AA independente |
| Tool-use multi-step | tau2 retail 69,24/airline 76,50/telecom 73,19 (vendor), mas **tau3 banking 18,88** (colapso; comparadores 90–98 em telecom). BFCL: só Nano reporta 53,8 (v4, vendor) | Vendor; AA tau3-banking 10,3% (B) |
| Instruction following | IFBench **70,86** (A) · 72,56 (B) · 81,7 (Ultra); Multi-Challenge 55,23 (B) — mid-tier sólido, não frontier | Vendor |
| Reasoning/sampling | `enable_thinking` on/off + medium effort; reasoning+resposta dividem `max_tokens`; vendor manda **temp 1,0 / top_p 0,95** para todas as tarefas | Card (vendor) |
| Inferência local | BF16: 4×H100 ou 2×GB200. **NVFP4 (QAT/distilação, não pós-hoc): 1×DGX Spark, RTX PRO 6000, H200, 2×H100 ou GB200**, qualidade ≈ BF16 por medida do vendor. Bolt (C): **24GB IQ2**, TB2.1 50,98, AA-LCR 64–70 | Cards HF (vendor) |
| Frontier (referência AA dez/2026) | Listings AA: Claude Fable 5/Opus 5/Sonnet 5 Index **65/59/55** vs. 14 (A) / 12 (Ultra) | AA sidebar (independente) |

Ausências buscadas e não encontradas: HumanEval/MBPP para A/B; BFCL para A/B/Ultra;
estudos de self-review, qualidade de testes escritos, comportamento em código sujo;
needle/lost-in-the-middle de adesão a rule-files.

### 2.2 Tier

**Open-weight forte e eficiente, um tier abaixo da frontier proprietária.** Acima da
mediana da sua classe aberta (AA 14 vs. mediana 5), bom em geração single-shot
(LCB 88,2) e custo/throughput (12B ativos, NVFP4 em DGX Spark, ~US$0,51/task AA);
fraco em execução agentic longa em harnesses não-vistos (TB, FrontierCode, tau3-banking).

### 2.3 Diretivas para este modelo

| Diretiva | Veredito | Fundamento |
|---|---|---|
| Constituição curta | **Manter curta, apertar placement** | RULER 95+ coexiste com AA-LCR 69 e IFBench ~71: janela 1M ≠ adesão mid-prompt. Manter breve; **emoldurar invariantes críticas no início+fim e repetir no prompt da tarefa**; detalhe vai para ferramentas, não prosa |
| Portões determinísticos (CRAP/mutation/coverage/dep) | **Manter limiares, apertar enforcement** | Alucinação medida ~30% + variância extrema de harness (SWE 53,7–60,5; TB 60,67→0,0 entre versões). Portão = ferramenta pinada rodando, nunca atestado do modelo. Mutation é o portão-chave (único que pega teste tautológico do modelo) |
| Values-not-disciplines | **Relaxar prosa de disciplina, não resultados** | Modelo RL-treinado p/ tool/multi-step, verboso (81K tok/task): disciplina narrada custa token sem benefício medido. Declarar valores, deixar portões verificarem; **não** relaxar thresholds de resultado |
| Aceite revisado por humano | **Apertar** | IFBench 70,86/Multi-Challenge 55,23 ⇒ misreading de spec é modo de falha realista; sem evidência de qualidade de test-oracle. Aceite **humano/autorizado e congelado antes** da implementação; testes do modelo são suplemento, nunca aceite único |
| Separação de papéis | **Apertar** | Sem dados de self-review; mesmo contexto = mesmos blind spots + alucinação/drift medidos. Revisor separado com contexto limpo, alimentado com **saída de portão (não resumo do implementador)**; implementador não aprova o próprio aceite |
| Lost-in-the-middle / rule-files longos | **Apertar** | Carregar repo inteiro (retrieval 256K–1M é real), mas tratar *adesão a instrução* como problema efetivo ≤256K: fatiar regras por tarefa, repetir portões no fim, verificar mecanicamente |
| Escopo anti-thrashing | **Apertar** | Área medida mais fraca (TB/FrontierCode/tau3). Fatias pequenas, seams definidos por humano, script de reprodução determinístico antes de fix, budgets duros de loop/tempo com escalação p/ humano |

**Nada relaxa em:** limiares de portões, revisão de aceite, separação de papéis.
Os modos de falha documentados são exatamente o que eles pegam.

---

## 3. Qwen 3.6 35B (backup local) — Qwen3.6-35B-A3B

### 3.1 Evidência

| Dimensão | Dado | Fonte/tipo |
|---|---|---|
| Identidade | 35B/3B ativos, MoE híbrido 256 experts (8 roteados+1 shared), Gated DeltaNet+atenção esparsa, multimodal, 262K (~1,01M YaRN), thinking default, `preserve_thinking` novo, Apache-2.0, 15/abr/2026 | HF `Qwen/Qwen3.6-35B-A3B` (org) |
| Coding (vendor BF16, scaffold interno) | SWE-Verified **73,4** · Multilingual 67,2 · Pro **49,5** · LCB v6 80,4 · TB 2.0 51,5. Irmão 27B denso: 77,2/59,3 no mesmo vendor | Model cards (vendor) |
| Coding independente | AA: TB-Hard 34,8 · TB 2.1 44,9 · SciCode **36,6**. Local NVFP4 (2×5060 Ti, vLLM): SWE-Verified **65,0** thinking-on (~8pts abaixo do vendor, harness confunde). Aider polyglot p/ 3.6: **sem entrada independente** (Qwen3-32B ancestral: 40,0%, formato de edição = ponto fraco histórico) | AA independente; HF Discussion #80 comunitário |
| Tool-use | Vendor: TAU3 67,2 · MCPMark 37,0 · MCP-Atlas 62,8 · Tool Decathlon 26,9. **AA independente: τ²-Telecom 95,3% vs. τ³-Banking 9,3%** (colapso multi-step fora do trilho). Sem BFCL independente p/ 3.6. Campo: loops com args errados, **paths longos corrompidos na tool-call mesmo com thinking nomeando certo**, bad-JSON vLLM+OpenCode mesmo FP16 | Vendor + AA + HF #51/#40 comunitário |
| Instruction following | IFBench: vendor (3.5) 70,2 → **AA independente (3.6) 64,4**; local NVFP4: IFBench 56,1 vs. IFEval 86,7 → segue formato simples, degrada em condicional composta (= compliance alucinada) | AA + comunitário |
| Contexto longo | Vendor **não publica** RULER/LongBench p/ 3.6. AA-LCR **71,7%** (Opus 4.5: 77,3). Ancestral 30B-2507 RULER: 98@4K→82,5@256K→72,8@1M (decadência monotônica). Vendor adverte manter ≥128K p/ preservar thinking — em tensão com VRAM local | AA independente; vendor ancestral |
| Local: VRAM | Pesos+runtime: 3-bit 17GB · **4-bit 23GB** · 6-bit 30GB · 8-bit 38–39GB · BF16 70GB. Em 24GB úteis: Q4 com contexto efetivo ~32–64K, não 262K (KV cache híbrido ~20KB/token BF16 estimados da config) | Unsloth (quant vendor); estimativa derivada |
| Local: quantização | MLX 27B proxy: KLD 8-bit 0,0028 → 4-bit 0,0227 (8×) → 3-bit 0,0734 com PPL quase imóvel (**perplexidade esconde drift**). NVFP4 35B ≈ BF16 em conhecimento (MMLU-Pro/GPQA). **Degrada primeiro:** paths/args longos exatos, IF condicional, multi-step longo — justamente cópia fiel e rastreio de estado | Unsloth (terceiro) |
| Velocidade | API AA ~104 tok/s + TTFT 32,2s (thinking longo); local NVFP4 210 tok/s agregados (2×5060 Ti); MTP/spec ≈1,15–1,25× | AA + comunitário |
| Falhas conhecidas | Drift formato XML tool-call (`qwen3_coder`), bug `</think>` prefill, repetição sem `presence_penalty` (subir penalty pode vazar idioma), greedy degrada, CUDA 13.2 gibberish. Qualidade de testes / messy-code: **sem estudo direto**; NL2Repo vendor 29,4 (spec→repo fraco vs. Opus 43,2) | HF (comunitário) + vendor |
| Gaps vs. Opus 4.5 (vendor) | SWE-Verified −7,5 · SWE-Pro −7,6 · TB2 −7,8 · SkillsBench −16,6 (maior gap agentic) · NL2Repo −13,8. Frontier 2026 já além do 4.5 ⇒ distância real **maior** | Vendor (vs. concorrente) |

### 3.2 Tier

**Tier-2 alto open-weight — backup crível para tarefas delimitadas com portões;
não substituto drop-in** em tarefas long-horizon, spec→repo ou multi-step com estado.

### 3.3 Diretivas para este modelo

| Diretiva | Como coder local | Como reviewer local | Fundamento |
|---|---|---|---|
| Constituição curta | **Manter + apertar layout:** curta, topo do system, **repetir gates críticos no fim** (sandwich) | Manter, checklist ultra-curto | IFBench 64,4 indep. |
| Portões determinísticos | **Apertar ao máximo:** única verdade; self-report não vale | Manter: reviewer propõe, gate decide | Compliance alucinada; τ³ 9,3 vs. 67,2 vendor |
| Recalibração values-not-disciplines | **Relaxar limiares absolutos, apertar tendência:** limiar frontier em backup que nunca passa ensina a burlar → usar "sem regressão no diff + mutation só nas linhas tocadas" | Relaxar p/ subjetivo; manter duro p/ determinístico | SWE local 65 vs. 73 vendor |
| Aceite revisado por humano | **Apertar:** spec→repo é elo fraco (NL2Repo 29,4); humano aprova aceite antes | Manter: reviewer local não aprova aceite sozinho | Reviewer mais fraco que autor frontier |
| Papéis autor/revisor separados | **Apertar:** contextos separados, **sem `preserve_thinking` compartilhado** (âncora = auto-justificativa) | Manter com teto: formato/deps/estilo sim; correção sutil não (SciCode 36,6) | Self-review mesmo ctx amplifica compliance alucinada |
| Specs descartáveis | Manter p/ specs de trabalho; **relaxar NÃO para aceite** (critérios de aceite não são descartáveis) | Manter: julgar contra aceite, não contra spec stale | Evita âncora velha sem perder contrato |
| Guard context window (local) | **Apertar com números locais:** tarefas em ~32–64K efetivos (Q4/24GB), handoff com resumo explícito, teto de saída p/ thinking, paths relativos curtos + schemas rasos (quant morde cópia longa primeiro) | Idem | 262K nominal colide com aviso ≥128K do vendor e com VRAM |

**Self-review:** relaxar a *confiança*, apertar o *protocolo*. Auto-revisão só vale como
gerador de checklist; cada item confirmado exige citação de saída de gate, nunca
"revisei e está correto". Como reviewer de autor mais forte, usar como segunda
opinião barata de formato/consistência, com arbitragem por gates+humano nos disputados.

---

## 4. Muse Ember 1.1 — alegação "≥ Opus 4.8" **não sustentada**

### 4.1 Evidência

| Dimensão | Dado | Fonte/tipo |
|---|---|---|
| Posicionamento (vendor) | Menor modelo da linha; planner maior planeja, Ember executa volume; comparadores oficiais: Haiku 5.5 e GPT-6 Luna (tier barato). Free até 2026-12-15, depois US$0,07/US$0,35·1M; 1M ctx/512K out; params não divulgados | Meta blog 2026-12-08 (vendor) |
| Inteligência geral | AA Intelligence Index **41** (v5.0.2, esforço max) vs. Haiku 5.5 37 abaixo; Wonder Full 50, Opus 5.5 59, Fable 5.2 65 acima; ~US$0,077/task. ~70× mais barato/token que Opus 4.8 (US$5/$25) | AA + Meta (independente/vendor) |
| Coding mergeável | FrontierCode 2.0.1 **29,7 < Haiku 5.5 34,9** — em trabalho real repo-scale mergeável, atrás até do tier barato do Claude. Coding Agent Index 46 (versão antiga do índice; não comparar com v2.0 Opus 5.5=61,7) | Meta/AA (vendor/independente) |
| Agentic (desenho dele) | TB 4.1-AA 54,0 · AutomationBench-AA 42,2 (Meta) · Agents' Last Exam 66,4 · Agent Arena 1.125 Elo (rank 27/75, independente, 09/dez) — força projetada: subagente alto-volume | Vendor + arena independente |
| Alucinação | AA Omniscience: alucinação **17,4% → 24,2%** na 1.1; acurácia 25,0% (menor da banda); não-alucinação 75,83% | AA (independente) |
| Reasoning suites clássicas | **Sem** SWE-bench Verified/GPQA/AIME/LiveCodeBench públicos de nenhuma fonte; sem IFBench; sem dados lost-in-the-middle/posição em contexto 100K+; sem métrica de honestidade/self-review | Ausência buscada 2026-12-10 |
| Verbosidade/opções | 95,9K tok/task AA ("somewhat verbose"); reasoning obrigatório (sem off, só piso de effort) | AA (independente) |
| Ref. Opus 4.8 (vendor Anthropic) | SWE-bench Verified **88,6%** · SWE-Pro 69,2% · GPQA 93,6% · TB2.1 74,6% · headline "4× menos provável deixar falhas no próprio código passar sem notar" | Anthropic 2026-05-28 (vendor) |

⚠️ Inconsistência aberta: AA FAQ lista AutomationBench-AA 71,6% para Ember 1.1 vs.
42,2% na tabela Meta (fonte AA v5.0.2) — churn de versão; tratar valores AA
AutomationBench como instáveis. TB varia >10pts por harness em qualquer modelo.

### 4.2 Julgamento

Ember 1.1 é um **excelente subagente barato** (AA 41 a US$0,07/$0,35) — claim
diferente de "nível Opus". A Meta nunca alega paridade Opus; seu próprio
FrontierCode fica atrás do Haiku. Usá-lo como **planner+executor+revisor único**
contradiz o desenho do vendor.

## 5. MiniMax M3.1 Flash — paridade estreita, não "≥ Opus 4.8"

### 5.1 Evidência

| Dimensão | Dado | Fonte/tipo |
|---|---|---|
| Identidade | ~428B/23B ativos (vendor), MoE multimodal 1M, reasoning obrigatório default **max**, US$0,15/$0,60·1M. Flagship da linha é M4 (AA 47), não Flash | MiniMax blog 2026-10-19; OpenRouter |
| Inteligência geral | AA Intelligence Index **29**; 138K tok/task; 17,9 min/task; TTFT 44,8s | AA (independente) |
| vs. Opus 5 (tabela vendor HF) | DeepSWE 73,7 vs. 74,0 (≈) · AutomationBench 62,8 vs. 50,3 (acima) · LOCA-256K 60,3 vs. 53,7 (acima) — **mas** TB 4.0 **38,1 vs. 51,8** · NL2Repo **61,2 vs. 75,3** · SWE-Refactor **23,0 vs. 31,0** · HLE **43,4 vs. 55,6**. BankerToolBench julgado pelo próprio M2.7 (`*` vendor-submitted) | HF MiniMaxAI (vendor) |
| AA independente (componentes) | SciCode 53,4% (≈ Opus 4.8 54,4) · AA-LCR 79,7% (≈ 77,7 do 4.8) — únicas paridades same-era vs. 4.8. Mas FrontierCode-AA 2.0 **20,8%** · TB 4.1-AA 25,8% · TB-Science **3,3%** | AA 2026-12-10 (independente) |
| Alucinação/abstenção | AA Omniscience **não-alucinação 6,31%** (responde em vez de se abster); Transparency 31º percentil (auto-sinalização de incerteza fraca) | AA (independente) |
| Thrashing em effort max | Hands-on independente (1 tarefa Python ×3 runs, 32 testes ocultos): effort low = 48s/17 steps, 96/96; **default max = 9,5 min/61 steps com loop sem progresso nas 3 runs**. Taxa erro tool-call 3,16% no período stealth | AtomicAgent 2026-10-20/23 (independente, N=1) |
| Suites clássicas | **Sem** SWE-bench Verified/Pro/GPQA/AIME/LiveCodeBench/IFBench públicos; sem métrica self-review; sem lost-in-the-middle | Ausência buscada |
| Ref. Opus 4.8 (AA componentes) | GPQA 92,0% · IFBench 62,2% · SciCode 54,4% · AA-LCR 77,7% · GDP.pdf 22,8% · TB2.1 84,6% (AA harness ≠ 74,6 Anthropic) | AA (independente) |

Padrão: fecha gaps em tarefas delimitadas test-passing; fica atrás em trabalho
aberto repo-scale / spec-driven / refactor.

### 5.2 Julgamento

Trabalhador agentic de baixo custo crível com paridade genuína em benchmarks
estreitos — **não** "pelo menos Opus 4.8" como afirmação geral. Sem dados
same-table vs. 4.8; os vs. Opus 5 já falsificam paridade repo-scale.

---

## 6. Matriz consolidada — diretivas Uncle Bob × modelo

Legenda: **M** manter · **A** apertar vs. regime frontier · **R** relaxar ·
**✕** não transferir o relaxamento de frontier. Coluna frontier = regime set/2026
descrito em `docs/references/uncle-bob-diretivas-agentes-ia.md` §3–§4.

| Diretiva | Frontier (ref. Uncle Bob set/2026) | Nemotron 3.5 Super VL | Qwen 3.6-35B local | Muse Ember 1.1 | MiniMax M3.1 Flash |
|---|---|---|---|---|---|
| Constituição curta (não prosa longa); críticos início+fim | M (curta) | M+A placement | M+A sandwich | M+A (sem dados IF; não assumir) | M+A (sem IFBench publicado) |
| Portões determinísticos CRAP/mutation/coverage/dep, rodados por ferramenta pinada | M | **M+A enforcement** | **M+A máximo** | **M+A** | **M+A** |
| Limiar CRAP (human 4 → agente 6 → frontier 12) | R até 12 proposto | ✕ teto ≤6, só atrás de outros portões | R p/ "sem regressão no diff", ✕ 12 | ✕ ≤6 no máx. | ✕ ≤6 no máx. |
| Funções pequenas relaxadas (memória do agente) | R | ✕ manter disciplina de tamanho (barata, model-independent) | ✕ manter | ✕ manter (FrontierCode atrás do Haiku) | ✕ manter (SWE-Refactor −8 vs. Opus 5) |
| Aceite Gherkin/QA revisado por humano, congelado antes | M | **A** (humano escreve/aprova; modelo não é aceite único) | **A** (spec→repo fraco) | **A** (alucinação 24,2%) | **A** (não-alucinação 6,31%) |
| Separação autor≠revisor, contexto limpo, revisor vê saída de portão | M (swarm; pessoal: sem revisor) | **A** obrigatório | **A** obrigatório, sem `preserve_thinking` compartilhado | **A** (e Ember como worker, não planner) | **A** obrigatório |
| Specs de trabalho descartáveis | R (efêmeras) | M/R p/ trabalho; aceite durável | M trabalho; aceite durável | M trabalho; aceite durável | M trabalho; aceite durável |
| "Não leia o código" (confiança cega) | R proposto p/ frontier | ✕ leitura por amostragem + portões | ✕ idem | ✕ idem | ✕ idem |
| Harness multi-agente → single-agent dialogue | R proposto p/ frontier | ✕ manter harness/papel separado | ✕ manter (backup delimitado) | ✕ **inverter**: harness planner→Ember worker é o desenho do vendor | ✕/parcial: single só delimitado low/medium effort; max default precisa de freio externo |
| Guard context window | M | A (adesão ≤256K efetiva, não 1M nominal) | A (32–64K efetivos Q4/24GB) | M (1M real; sem dados de adesão longa) | M+A (effort caps p/ não comer orçamento em loops) |
| Budgets de loop/tempo/steps + detecção de thrashing | Implícito | **A explícito** | **A explícito** | A (verbose 96K tok/task) | **A explícito** (loops em max nas 3 runs) |
| Responsabilidade/sign-off humano | M sempre | M sempre | M sempre | M sempre | M sempre |

### Leitura da matriz

- **Coluna frontier não é transferível por analogia de marketing.** Os relaxamentos
  dele foram calibrados em modelos que ele observou "outgrowing" os constraints
  (Grok/Claude/Codex-class, 45-min de diálogo senior-level). Nenhum dos quatro
  modelos-alvo tem essa evidência pública; dois (Ember/MiniMax) têm evidência
  contrária em proxies diretos (FrontierCode, SWE-Refactor, NL2Repo, alucinação).
- **O que relaxa em todos:** cerimônia de processo em prosa. Declarar values,
  deixar portões verificarem outcomes — isso é barato e não depende do tier.
- **O que aperta em todos:** tudo que é enforcement/sem-outra-testemunha (portões
  pinados, aceite congelado humano, revisor limpo vendo evidência bruta, budgets).

## 7. Uso recomendado por modelo (neste projeto)

- **Nemotron 3.5 Super (principal pós-janela gratuita):** coder com aceite congelado por humano,
  portões pinados (CRAP/mutation/dep-check) como única verdade, revisor separado
  de contexto limpo alimentado por saída de portão. Pin harness+versões (variância
  SWE 53,7–60,5/TB 60→0 é risco operacional real). Medium effort p/ rotina é troca
  custo/latência plausível do vendor — validar no próprio repo (§8) antes de
  sobrepor temp 1,0 default.
- **Qwen 3.6-35B-A3B (backup local):** tarefas fatiadas cabendo no contexto efetivo
  local, paths relativos curtos, `preserve_thinking` desligado entre autor/revisor,
  thresholds por "sem regressão no diff tocado". Papel de reviewer: segunda opinião
  barata de formato/consistência, nunca portão de correção sutil. Confirmar se o
  artefato é 35B-A3B ou 27B denso antes de reutilizar números.
- **Muse Ember 1.1 (janela gratuita — roteamento vigente): principal e workers em
  tudo.** Decisão do usuário (2026-12-10): a oferta *free* entrega TPS maior que o
  Nemotron (premissa registrada, a revalidar contra rate limits reais). Divergência
  consciente do desenho vendor (§4): o planner também é Ember, **mas** autor≠revisor
  segue valendo — revisão por invocação limpa distinta alimentada por saída de portão,
  aceite congelado e sign-off humanos intactos (ADR 0005 itens 2–4).
  Alucinação 24,2% ⇒ aceite e portões continuam humanos/determinísticos.
  Janela/Kilo: disponível free/pago no catálogo. Pós-janela: §10.4 ou Nemotron/Qwen.
- **MiniMax M3.1 Flash (opcional):** tarefas tool delimitadas em **effort low/medium**
  (default max = loops medidos), com caps externos de steps/tempo. Não atribuir
  spec→repo ou refactor amplo como tarefa única sem aceite humano intermediário.

## 8. Protocolo para falsificar/validar claims no próprio repo

Benchmarks públicos não certificam *este* repo (variância >10pts por harness).
Antes de relaxar qualquer portão para qualquer modelo acima:

1. **A/B same-harness, same-repo:** mesmo scaffold/versão, mesmo effort, tarefas
   reais deste projeto (ver `docs/plans/04-benchmark-avaliacao.md`,
   `09-plano-de-testes.md`); 30–60 min de tarefas próprias batem leaderboard.
2. **Métricas que importam aqui:** mutation score dos testes *gerados pelo modelo*;
   taxa de "done" falso (declara pronto com teste falhando); custo por mudança
   mergeável (não por token); loop/tool-error rate; adesão a invariante plantada
   no início/fim de constituição longa (teste lost-in-the-middle local).
3. **Critério de relaxamento:** só relaxar limiar (ex.: CRAP) se, no A/B local,
   o modelo menor-com-limiar-relaxado empata com o regime stricto em mergeabilidade
   **e** sem aumento de sobreviventes de mutação/defeitos escapados. Ausência de
   métrica pública de honestidade/self-review (Ember/MiniMax) conta como evidência
   contra relaxamento, não como neutro.
4. **Head-to-head que faltaria p/ "nível Opus"** (Ember/MiniMax): SWE-bench
   Verified/Pro ou DeepSWE/FrontierCode vs. Opus 4.8, mesmo harness/effort,
   gap ≤~5pts — hoje inexistente p/ Ember; p/ MiniMax existe só vs. Opus 5 e já
   falsifica paridade repo-scale (NL2Repo/SWE-Refactor/TB).

## 9. Decisões — confirmadas 2026-12-10

- [x] Artefato Nemotron: **3.5 Super VL** (`NVIDIA-Nemotron-3.5-Super-VL-120B-A12B`, candidato A) — §1.1, §2.
- [x] Artefato Qwen: **3.6-35B-A3B** (27B denso excluído: não cabe em VRAM) — §1.2, §3.
- [x] Muse Ember 1.1: janela **gratuita de ~1 semana** cobre este projeto (declaração do usuário, 2026-12-10); depois, modelos pagos do tier MiniMax (§10) ou Nemotron/Qwen locais. ⚠️ A fonte pública (Meta) indicava gratuidade até **2026-12-15** — confirmar a data de expiração no catálogo antes de planejar tarefas dependentes dela.
- [x] Sucessores pagos no tier MiniMax Flash: ranqueados em §10 (DeepSeek V4.1 Flash-1017 / GLM-5.3-Flash / Qwen3.8-Flash / Haiku 5.5 / MiniMax M3.1 Flash incumbente).
- [ ] Rodar protocolo §8 (A/B local) antes de qualquer relaxamento de CRAP/funções/harness. — **Permanece aberto por desenho**: gate prévio a qualquer relaxamento de limiar (revisão só na fase 5 do plano 12), não pendência de leitura.
- [x] Papéis na janela Ember: **Ember 1.1 = principal + workers** durante a janela gratuita (decisão do usuário, 2026-12-10; ADR 0005 itens 4 e 7). Autor≠revisor mantido via invocações limpas distintas + portões; planner também Ember não relaxa aceite/sign-off humanos.

## 10. Tier pago pós-janela Ember — candidatos no preço do MiniMax M3.1 Flash (e abaixo)

> Levantamento 2026-12-10 (OpenRouter API + AA + cards vendor). Baseline verificado:
> **MiniMax M3.1 Flash = US$0,15/$0,60 por 1M** (in/out), 1M ctx, AA Index 29,
> AA US$0,49/task, 138K tok/task de saída.
>
> **Barra operacional "nível Opus"** (referência Opus 4.8: SWE-V 88,6 vendor; AA GPQA
> 92,0 · AA-LCR 77,7 · SciCode 54,4 · TB2.1 84,6 · τ³-Banking 34,2):
> MEETS = ≥90% do Opus nesses componentes + SWE-V ≥85. CLOSE =
> frontier-adjacent (GPQA ≥90, AA-LCR ≥77, SciCode ≥50, TB2.1 ≥78 harness-comparável).
>
> **Resposta honesta: nenhum modelo neste tier MEETS a barra.** Quatro chegam a CLOSE
> (três open flash + Haiku 5.5). Índices AA entre versões (v4.1 → v5.0.2) **não são
> comparáveis** — só comparações within-v5 valem abaixo.

### 10.1 Open-weight flash (hospedados baratos)

| Modelo (OpenRouter ID) | Preço in/out ·1M | AA Index v5 | Coding (destaque) | Veredito |
|---|---|---|---|---|
| **DeepSeek V4.1 Flash-1017** `deepseek/deepseek-v4.1-flash-1017` | **US$0,045/$0,25** (3,3×/2,4× mais barato que MiniMax) | **32** | DeepSWE vendor 77,0 (≥ Opus 5 na mesma tabela) · SciCode AA 55,9 (>Opus 4.8 54,4) · TB4.1 AA 32,3 | **CLOSE** — melhor valor bruto. Lacuna: **GPQA ausente** em toda fonte; não-alucinação AA 35,9% (fraca) |
| **GLM-5.3-Flash** `z-ai/glm-5.3-flash` | US$0,105/$0,34 | 28 | SWE-V 79,1 (run NVIDIA/Nemo Gym, melhor do tier) · TB2.1 AA **84,3** (= Opus 4.8) · τ³-Banking AA **47,2** (> Opus 34,2) · não-alucinação **61,65%** (melhor do tier) | **CLOSE** — único com SWE-V/TB independentemente corroborados em paridade Opus; mais lento (37,9 min/task AA) e FrontierCode-AA baixo (17,2) |
| **Qwen3.8-Flash** `qwen/qwen3.8-flash` (pesos Flash-Next) | US$0,113/$0,382 | 28 | TB2.1 AA **86,1** (melhor do tier, >Opus) · GPQA AA 92,3 · SWE-Pro vendor 62,5 (DeepSWE vendor "best-of-2-harnesses" — infla comparabilidade) | **CLOSE** — atenção: licença **Qwen Community** (restrições comerciais), não Apache/MIT; maior consumo de entrada (27,2M tok/task AA) |
| DeepSeek V4.1 Flash `deepseek/deepseek-v4.1-flash` | US$0,12/$0,48 | — (superseded) | TB2.1 vendor 90,6 · AA-LCR AA 84,0 (melhor do tier) | CLOSE, mas dominado pelo 1017 acima |
| **MiniMax M3.1 Flash (incumbente)** `minimax/minimax-m3.1-flash` | US$0,15/$0,60 | 29 | DeepSWE vendor 73,7 · AutomationBench-AA 72,5 (melhor do tier) · **não-alucinação 6,31%** ⚠️ | **CLOSE em capacidade, BELOW em confiabilidade** — alucinação é o risco decisivo p/ agente desacompanhado |

Excluídos por preço/evidência: Kimi K2.x (sem variante Flash ≤ tier; mais barato é
~3–4× o preço do MiniMax e TB4.1-AA ≈0–1%); MiniMax M3 não-Flash (AA 19, TB4.1 2%);
GLM-4.7-Flash e Qwen3-Coder-Next (geração anterior, fracos no AA); Qwen3.6/3.7-Flash
e Qwen3-Coder-Flash hospedados (sem pesos oficiais/AA — evidência insuficiente).

### 10.2 Proprietários baratos

| Modelo | Preço in/out ·1M | AA Index | Coding (destaque) | Veredito |
|---|---|---|---|---|
| **Claude Haiku 5.5** `anthropic/claude-haiku-5.5` | **US$0,10/$0,50 até 100K tok de prompt; US$0,50/$2,50 acima** ⚠️ | **37** (max) · US$0,41/task AA | SciCode 55,0 · AA-LCR 82,7 (>Opus) · TB4.1 33,3 · FrontierCode-AA 34,9; **sem SWE-V publicado**; verboso em max (226K tok/task; em high: 88K, Index 30) | **CLOSE** — mais próximo no geral e único que bate o MiniMax em Index por lista mais barata; armadilha de preço: sessão longa cruza 100K e reprecifica ~4× |
| GPT-5.4 nano `openai/gpt-5.4-nano` | US$0,20/$1,25 | não publicado | SWE-Pro vendor 52,4 · IFBench AA 75,9 (>Opus) · TB4.1 0,5 | CLOSE/BELOW — melhor valor OpenAI; custo efetivo não verificável (AA sem $/task) |
| GPT-5.4 mini `openai/gpt-5.4-mini` | US$0,75/$4,50 (5×/7,5×) | não publicado | SWE-Pro 54,4 · TB2.0 60,0 vendor, TB4.1-AA 2,0 | CLOSE em raciocínio, BELOW em agentic; preço mata o valor |
| Gemini 3 Flash Preview | US$0,50/$3,00 (acima do tier) | não publicado | LCB 90,8 · GPQA 89,8 · IFBench 78,0 (AA) — exames fortes | BELOW p/ coding agent: sem prova agentic (SWE/TB4.x/FrontierCode) e acima do preço |
| Gemini 3.5 Flash-Lite | US$0,30/$2,50 | 12 | FrontierCode 6,0 · TB4.1 1,0 · conciso (30K tok/task) | BELOW — tokens baratos, agente fraco |
| Grok 4.3 | US$1,25/$2,50 (8×) | não publicado | GPQA 90,1 · IFBench 81,3 (AA) · TB4.1 0,0 | BELOW — sem tier "Fast/Code Fast" no catálogo dez/2026 |

Borda: Mistral Small 4 (US$0,15/$0,60, pesos abertos Apache-2.0) — sem página AA nem
números SWE/TB; **não ranqueável** por evidência. Muse Ember 1.1 pós-free
(US$0,07/$0,35, AA 41) permanece competitivo neste tier como worker (§4) — sua
limitação é de papel (subagente), não de preço.

### 10.3 Preço de lista ≠ custo efetivo (token consumption)

- AA $/task (base AA, com cache): MiniMax M3.1F **US$0,49** < Qwen3.8F US$0,57 <
  GLM-5.3F US$0,58 < DS1017 US$0,60. **Estimativa grossa pré-cache** (entrada AA
  16–31M tok/task domina): DS1017 ≈US$1,41/task < GLM ≈US$1,74 < Qwen ≈US$3,13 ≈
  MiniMax ≈US$3,16. Com cache de prompt (todos anunciam 80–98% de desconto),
  **taxa de cache-hit — não preço de lista — é a variável decisiva**.
- Haiku 5.5: custo AA baixo esconde (a) verbosidade em effort max e (b) reprecificação
  automática acima de 100K de prompt. Em sessões longas de coding agent, orçar pelo tier US$0,50/$2,50.
- GPT-5.4 mini/nano: AA não publica $/task nem tok/task — custo efetivo **não verificável**; não confiar em matemática de lista.

### 10.4 Recomendação de tier pago (pós-janela Ember)

1. **DeepSeek V4.1 Flash-1017** — default de valor: mais barato da lista, AA 32,
   DeepSWE/SciCode em nível Opus na sua classe. Exige portões (não-alucinação 35,9%).
2. **GLM-5.3-Flash** — quando confiabilidade pesar mais que velocidade: melhor
   corroboração independente (SWE-V 79,1/TB2.1 84,3) e menor alucinação do tier.
3. **Haiku 5.5 (effort high)** — alternativa proprietária se prompts ficarem ≤100K
   ou se o orçamento absorver o tier alto; em high mantém Index 30 com 88K tok/task.
4. **MiniMax M3.1 Flash (incumbente)** — competitivo e já conhecido, mas a
   não-alucinação de 6,31% o desqualifica como agente desacompanhado; manter só
   sob portões+aceite humano (regime já travado na ADR 0005).
5. Qwen3.8-Flash só se a licença Community for aceitável para o uso.

Disponibilidade local confirmada (catálogo `agent_manager_models`, 2026-12-10):
DeepSeek V4.1 Flash-1017 (Kilo+OpenRouter), GLM-5.3-Flash (Kilo+OpenRouter),
Qwen3.8-Flash (Kilo+OpenRouter), Haiku 5.5 (Kilo+OpenRouter), MiniMax M3.1 Flash,
Muse Ember 1.1 (free+pago). Nenhuma inclusão acima implica relaxamento de
portões: "CLOSE" é veredito de capacidade, não de confiança desacompanhada.

---

## Fontes (seleção, com tipo)

- NVIDIA cards: Nemotron-3.5-Super-VL-120B-A12B (BF16/NVFP4) 2026-10-15; Nemotron-3-Super-120B-A12B 2026-03-11; Nemotron-3-Ultra-550B-A55B 2026-06-04; Nemotron-3.5-Bolt-74B-A9B-24GB; Llama-3.3-Nemotron-Super-49B-v1.5 — https://huggingface.co/nvidia (vendor)
- Artificial Analysis (independente, acesso 2026-12-10): páginas de Nemotron-3.5-Super-VL, 3-Super, 3-Ultra, Bolt, Qwen3.6-35B-A3B, Muse Ember 1.1, MiniMax-M3.1-Flash, Claude Opus 4.5/4.8 — indices v5.0.2, componentes AA-LCR/IFBench/SciCode/TB/Omniscience
- Qwen: model cards Qwen3.6-35B-A3B / Qwen3.6-27B (vendor); Unsloth guias de quantização (terceiro); HF Discussions #40/#51/#80 (comunitário)
- Meta: https://research.meta.ai/blog/muse-ember-1-1 (2026-12-08, vendor); https://research.meta.ai/blog/muse-ember (1.0)
- MiniMax: https://www.minimax.io/blog/minimax-m31f (2026-10-19, vendor); https://huggingface.co/MiniMaxAI/MiniMax-M3.1-Flash (tabela vs. Opus 5, vendor); AtomicAgent hands-on 2026-10-20/23 (independente, N=1)
- Anthropic: https://www.anthropic.com/news/claude-opus-4-8 (2026-05-28, vendor, referência Opus 4.8)
- OpenRouter API `https://openrouter.ai/api/v1/models` + catálogo `agent_manager_models` (plataforma, 2026-12-10) — IDs, contextos, preços, efforts
- Uncle Bob: `docs/references/uncle-bob-diretivas-agentes-ia.md` (tabela de evidência completa)
- §10 tier pago: OpenRouter API (preços/catálogo, acesso 2026-12-10); AA páginas de DeepSeek-V4.1-Flash-1017, GLM-5.3-Flash, Qwen3.8-Flash-Next, Claude-Haiku-5.5, GPT-5.4-mini/nano, Gemini-3-Flash/3.5-Flash-Lite, Grok-4.3 (independente); cards vendor HF DeepSeek/GLM/Qwen/MiniMax + tabela NVIDIA NeMo Gym no card Nemotron-3.5-Super-VL (vendor concorrente); Anthropic/OpenAI/Google newsroom (vendor, preços/features)
