# Script — bullet points por estação (7 minutos)

Relógio-alvo: **6:00 de apresentação + 1:00 de perguntas**. Ensaie com timer.
Notas completas vivem em cada slide (`data-notes`, tecla `S`).

## 0:00–0:20 · Título

- Uma frase: "Construí um agente que compra informação pagando em USDC — com teto de gasto que nem o chat consegue ultrapassar — e vou mostrar quanto ele economiza."
- Não explicar arquitetura ainda. Promessa + prova visual (settlement real) ao fundo.

## 0:20–1:20 · Problema (1 min)

- Como é hoje: cupons procurados na web, encontrados só na sorte; frete só aparece no fim da compra.
- KPI (trilha Compras): **custo médio final por pedido** = produto + desconto + frete.
- Sem ferramentas (Z, Nano-M): **R$ 2.097,50/pedido** em média (oráculo determinístico, 20 casos).
- Declarar: dados simulados (catálogo fictício, oráculo determinístico).

## 1:20–3:20 · Solução (2 min)

Caminhar pelo diagrama do fluxo (estação sem fragmentos):

- Decidir produto: a tool call grátis `product_catalog` resolve o produto, sem gastar nada; depois o pago (âmbar) só roda onde muda a decisão — Loja específica? Sim: Caminho Exato (`store_applicable_coupons` + `shipping_quotes`); não: Melhores Ofertas (`aggregator_coupons` + `shipping_quotes*`, *só se couber no budget); fim: Apresentar melhor oferta. Errou: admite o limite sem inventar ranking.
- **Antes de assinar qualquer coisa**, o sistema confere saldo + teto. O chat não pode aumentá-lo.
- Consulta paga via x402: 402 → assina (EIP-712) → retry recebe; o facilitador CDP liquida US$ 0,01 ao seller (Base Sepolia).
- Traces ao vivo ao lado do chat, por turno: verde grátis, amarelo pago, vermelho erro — chips por ferramenta, gasto por turno (Plan 80).
- Frase-âncora: "Sem pagamento válido, o recurso nunca é entregue — fail-closed."
- Exemplo concreto: "O mesmo fone: loja A etiqueta R$ 182,01; com PRIMEIRA30 cai para R$ 163,81 antes do frete" (caso real dos benchmarks: 190,26 → 172,06 com frete).

## 3:20–6:20 · Resultado (3 min)

Reserve 90s para demo, 90s para números:

- **Demo ao vivo (AWS):** abrir o frontend publicado; um pedido de compra ponta a ponta; mostrar a resposta com cupom/frete. Login convite-only já ativo no frontend publicado: usar a credencial de convite; se a página de login falhar, demonstrar o fluxo host como plano B.
- **KPI, mesmos casos:** baseline etiqueta **R$ 188,27** → agente (com ferramentas pagas) **R$ 185,67** (n=7, média/pedido).
- **Decisão que mais contribuiu:** Galaxy S25 na 1ª compra: sem ferramentas R$ 3.329,85 → com ferramentas FULL R$ 2.744,53, −R$ 585,32 (TECH25 na china_store + frete); e o PRIMEIRA30 segue −R$ 18,20 no caso fone. Secundária: pickup economiza R$ 5,15 de frete no caso standard→pickup e ainda evita pagar a consulta de frete.
- **Gasto separado, como pede o enunciado:** liquidação real em testnet = **0,01 USDC** (tx `0xe6ff…a88e`, 1 settle); benchmarks offline = 0,00 USDC; custo de tokens do benchmark em AWS ≈ US$ 0,23/suite completa (não é USDC).
- Se a demo falhar: plano B — vídeo/capturas em `assets/` (enunciate).

## Bench (reserva · perguntas)

- Dois slides com resultados pico-m (20 casos por célula; oráculo determinístico; dados simulados — não apresentar como leaderboard).
- Bench 0,05 USDC (todos os braços): Z 16/20 (R$ 2.097,50) · AB 20/20 (R$ 2.025,79, Δ −R$ 71,71) · FULL 18/20 (R$ 1.931,32, Δ −R$ 166,18) · oracle_best 20/20 (R$ 1.767,96, Δ −R$ 329,54).
- Bench FULL (todos os tetos): 0,05 → 18/20 (captura 50,43%) · 0,10 → 20/20 (R$ 1.812,79, 86,40%) · 0,20 → 20/20 (R$ 1.802,20, 89,61%) · oracle_best 100%.
- Fonte dos números: `README.md` §pico-m results e `benchmarks/results_pico_m_budgets.json`; receita em `presentation/data.md`.

## Gauntlet (reserva · antes de Mutação)

- Uma frase: "Quem fez não julga o próprio código: aceite congelado por humano antes do código, gates determinísticos fixados são a verdade, e volta no máximo 2 vezes pelo mesmo motivo."
- Caminhar pelo grafo (inglês, pills da esquerda para a direita): Specifier (spec + deltas Gherkin) → Human freeze → Coder (TDD + testes focados) → Cleaner (duplicação + CRAP + dead code; teto CRAP < 10, só splits que preservam comportamento) → Architect (deps direction, report-only) → Hardender (mutmut survivor killing; survivors morrem por pins só-de-testes, PASS = survived=0 e unchecked=0) → QA clean-context (aceite congelado via interfaces públicas; não roda CRAP nem mutmut) → PASS → Human sign-off.
- Bounce-backs tracejados (CRAP≥10/clones, survivors, bounce do QA) voltam ao Coder, máx. 2 voltas e depois escala ao humano; Merge (coordinator) fecha o loop, só com gates verdes. Corredor polonês: autor ≠ revisor em cada estação.
- Gatilho: reserva/perguntas — não desloca demo (90s) nem KPI (90s). Detalhe: `presentation/gauntlet.md`.

## Mutação (reserva · perguntas de confiança)

- Slide 1 (a função): `_signature_from_der` recusa fail-loud — range de r/s, low-s, e só emite se a recuperação cair no payer; os pontos verdes no ar são onde o mutmut mexe (comparações, constantes, operadores). Nessa função sobreviveram 25 mutantes.
- Slide 2 (o sobrevivente _29): trocar `==` por `!=` na chave do payer aceitaria a chave errada — com payer e recovered diferentes, o mutante aceita; o teste antigo não assertava a recusa. O teste endurecido (`tests/test_buyer_hardening.py`) assertando a mensagem exata do payer e nenhuma assinatura emitida mata o mutante (59/59 no escopo).
- Tendência: o ledger começou com 110 mutantes que nenhum teste coletado alcançava; 75 testes depois, 0/0 — e os 5 equivalentes viraram decisão humana + refactor, não afrouxamento. Repo: 764 → 3.944 mutantes mortos, sobreviventes 0.
- Frase para dizer: "Esta comparação é a única coisa entre a assinatura de uma chave errada e um cabeçalho de pagamento que afirma ser nosso — e, por uma fatia, o teste de mutação provou que nenhum teste que o gate realmente executa estava olhando para esta linha."
- Limite honesto: o facilitador do seller reverifica o ecrecover contra o `from`, rejeita a prova forjada; fundos não se movem nesse caminho. O que quebra é o contrato de integridade exatamente na fronteira que cria a autorização, silenciosamente, numa "limpeza" de um caractere.
- Gatilho: reserva/perguntas — não desloca demo (90s) nem KPI (90s); entra com "como confiam no código dos agentes?" ou tempo sobrando. Detalhe: `docs/plans/74-mutation-metrics.md` §3.2, `presentation/gauntlet.md`.

## ROI (fechamento · reserva)

- Facilitador CDP: 1.000 liquidações/mês grátis; depois US$ 0,001/tx flat (gas embutido).
- Margem por chamada paga: 90–97% a preços atuais; por jornada ≈US$ 0,060 — com o modelo (≈US$ 0,021/jornada, MID) ≈60%.
- Breakeven de custo fixo: **~39 jornadas/mês** (hospedagem Lambda) vs ~965 (baseline Fargate+ALB).
- Construção: 2,5B tokens de entrada (95% cache), 20M de saída (telemetria do apresentador) — rodar custa centavos, construir se paga rápido.
- Tabela (ROI código): "e se pagássemos a API?" — sobre a base declarada, DeepSeek ≈US$ 4,40, Ember ≈US$ 11,35, GLM ≈US$ 18,75, Haiku ≈US$ 30,50; suíte completa de benchmark ≈ US$ 0,23.
- Próximo passo: signer KMS de produção e mainnet precificada; login convite-only já está no ar.
- Fonte completa: `docs/plans/53-unit-economics.md`.

## Perguntas prováveis (1 min + sobra)

- "O agente pode gastar mais que o teto?" → Não: verificação pré-assinatura no servidor; demonstrar teto 0,05 → 0,03 bloqueado.
- "Como confiam em código escrito por agentes?" → remeter à seção Mutação acima (reserva).
- "E sem login?" → buyer responde 401 e nenhuma tarefa é criada (teste do enunciado).
- "Por que Lambda e não ECS?" → SCP da conta educacional nega ELB/CloudFront; stacks Fargate seguem no repo para contas sem restrição (Plan 52).
- "Isso é lucro?" → Aos preços atuais, sim acima de ~39 jornadas/mês; detalhe no Plan 53.
- "O que falta para produção?" → Login na UI já no ar (convite-only, Plan 55); faltam signer KMS e mainnet precificada.
- "Estado perdido entre turnos?" → Causa: isolamento por cópia do `AgentState` (Plan 77 §13) — corrigido com sincronização de volta ao fim do turno.

## Nunca dizer

- Que os dados de catálogo são reais (são simulados — rotulado nos slides).
- Que o cadastro é público (é convite-only; o login na UI já existe e o backend 401 sem token já é real).
- Confundir USDC de teste com custo AWS de tokens (linhas separadas).
