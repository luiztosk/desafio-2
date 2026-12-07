# Desafio individual · Agentic Payments com x402

Construa um agente que receba uma tarefa e opere com um teto de consultas configurado na aplicação, decida se vale a pena comprar uma informação ou um serviço e use o resultado para responder ao usuário. Você será responsável pelos dois lados da compra: a API que vende o recurso (*seller*) e o agente com carteira de teste que o consome (*buyer*).

Crie seu próprio repositório no GitHub desde o início, aplique as práticas de desenvolvimento com agentes do workshop e publique a aplicação na AWS. Os dados de negócio podem ser fictícios. O pagamento deve percorrer o fluxo x402 em rede de teste.

## Escolha uma trilha

Implemente os **três endpoints pagos de uma trilha**. Os dois primeiros representam fornecedores concorrentes. O terceiro vende informação complementar. As três rotas podem rodar em uma única API na AWS. Os preços abaixo são exemplos por chamada, em USDC de teste. Use reais para os preços de produtos, passeios e fretes.

### Viagens · Qual roteiro cabe no dia do viajante?

| Endpoint | Preço | Informação vendida |
|---|---:|---|
| `GET /agenda/cotacoes` | 0,01 | Sessões e preços de atrações por data, com atualização diária. Útil para comparar dias quando há flexibilidade. |
| `GET /bilheteria/cotacoes` | 0,03 | Preço final, horário e vagas disponíveis por sessão no momento da consulta. Útil para um grupo que precisa de lugares hoje. |
| `GET /mobilidade/tempo-de-trajeto` | 0,02 | Duração estimada do deslocamento entre duas atrações, por horário e meio de transporte. |

**Exemplo de pedido.** “Somos quatro, saímos do museu às 14h e queremos fazer um passeio de barco hoje.” Se a bilheteria tiver quatro vagas às 14h30 e às 16h, um trajeto de 45 minutos muda a escolha. Para comparar preços na próxima semana, a agenda diária pode bastar.

### Compras · Qual loja oferece o menor preço final?

| Endpoint | Preço | Informação vendida |
|---|---:|---|
| `GET /agregador/cupons` | 0,01 | Cupons divulgados por várias lojas, validade e regras públicas. Útil quando o comprador ainda está escolhendo a loja. |
| `POST /loja/cupons/aplicaveis` | 0,03 | Melhor cupom aceito para um carrinho e perfil de cliente específicos, com subtotal após o desconto. |
| `POST /entregas/cotacoes` | 0,02 | Frete e prazo das ofertas finalistas para o CEP informado. |

**Exemplo de pedido.** “Onde este fone sai mais barato com entrega? É minha primeira compra na loja B.” A oferta pública da loja A é R$ 200 com frete grátis. O cupom confirmado na B reduz o produto para R$ 180, mas o frete custa R$ 28. Com entrega, A vence. Se o usuário optar por retirada gratuita, a consulta de frete perde a utilidade.

### Logística · Qual transportadora atende ao prazo?

| Endpoint | Preço | Informação vendida |
|---|---:|---|
| `POST /rede-economica/cotacoes` | 0,01 | Cotações por rota, peso e volume, com preços e prazos em dias. Útil para entregas flexíveis. |
| `POST /rede-expressa/cotacoes` | 0,03 | Cotações com janela de coleta e hora prevista de entrega. Útil quando há horário-limite. |
| `GET /historico/pontualidade` | 0,02 | Percentual de entregas no prazo por transportadora e rota, com período e tamanho da amostra. |

**Exemplo de pedido.** “Preciso entregar até sexta às 12h. Aceito pagar até R$ 10 a mais por uma transportadora com melhor histórico.” Se apenas uma cotação expressa cumprir o prazo, o agente já pode encerrar. Se duas cumprirem e a diferença for R$ 6, consultar a pontualidade ajuda a escolher.

## O que implementar

- **GitHub.** Siga os workflows do workshop. Inclua instruções para o agente de código e um exemplo de configuração com valores fictícios. [Workshop](https://github.com/gabrielmissio/Workshops-Agentic-Payments-2026-02)
- **Seller.** Proteja as três rotas com x402 v2 na Base Sepolia. Cada rota anuncia seu preço fixo via HTTP 402 e entrega o recurso após pagamento válido.
- **Buyer.** O agente compara as ofertas, escolhe se compra e informa o resultado e o total gasto. Publique gratuitamente preço, cobertura e atualização de cada oferta.
- **Orçamento por tarefa.** Configure o teto antes da execução em *Opções avançadas* ou por CLI. Sugestão de padrão: 0,05 USDC de teste. Zero desativa compras. Só o backend controla o teto. Mensagens do chat e argumentos do modelo não podem alterá-lo.
- **Autorização e carteira.** Antes de assinar, valide rede, ativo, destinatário e valor contra o saldo disponível (teto menos gastos confirmados e reservas pendentes). Mantenha a chave privada fora de variáveis de ambiente em texto claro, arquivos, Git, prompts e logs.
- **Acesso ao agente.** Use Amazon Cognito com cadastro público desabilitado e acesso somente por convite. Exija login no frontend e valide o token de acesso em cada rota do backend que inicie tarefas, configure o teto de gasto ou acione o buyer. Os clientes x402 devem conseguir consultar as ofertas do seller e pagar pelo recurso sem login no Cognito.
- **AWS.** Publique a aplicação por **deploy manual** (preferencia por CDK ou Terraform), via console, CLI ou IaC (infraestrutura como código executada) no terminal. É proibido fazer deploy via CI/CD, inclusive por botão ou aprovação manual. Use os workflows para lint, testes e build. A rede de teste e o facilitador podem ser externos.

**Opcional:** ofereça pagamento humano via MetaMask na mesma rota x402, com a página hospedada na AWS.

## Primeira compra em testnet

1. Gere a carteira do buyer. Prefira uma chave AWS KMS `ECC_SECG_P256K1` com uso `SIGN_VERIFY` e restrinja `kms:Sign` à role de pagamento nessa chave. Se usar outra custódia, explique quem pode assinar e como o acesso é auditado. [Guia do KMS](https://docs.aws.amazon.com/kms/latest/developerguide/symm-asymm-choose-key-spec.html)
2. **Abasteça a carteira.** Selecione **USDC** e **Base Sepolia**, cole o **endereço público do buyer** e solicite os tokens de teste. [Faucet oficial da Circle](https://faucet.circle.com/)
3. Teste o HTTP 402 em uma rota e conclua uma compra com um cliente simples. Depois conecte a ferramenta ao agente. [Quickstart do seller](https://docs.x402.org/getting-started/quickstart-for-sellers) · [Quickstart do buyer](https://docs.x402.org/getting-started/quickstart-for-buyers)

## Viabilidade econômica

Simule **um endpoint na Base Mainnet**. Compare dois volumes mensais e calcule receita, custos, resultado e preço de equilíbrio por consulta. Separe os custos do seller (liquidação, AWS e dados) dos custos do buyer (consultas, inferência e custódia). Cite fontes, região e hipóteses. As compras da demo acontecem na Base Sepolia.

**Exemplo.** Com 1 USDC = US$ 1, preço de 0,01 USDC, US$ 5 fixos/mês e US$ 0,002 variáveis por venda, o resultado é **−US$ 4,20 em 100 vendas** e **+US$ 66 em 10.000**. A conta usa o facilitador CDP, com franquia mensal de 1.000 liquidações e US$ 0,001 por excedente (referência de 04/12/2026). Para liquidação própria, estime gás L2 e publicação na L1. [Tarifas CDP](https://docs.cdp.coinbase.com/x402/seller/facilitator) · [Taxas da Base](https://docs.base.org/specifications/transactions/network-fees) · [Preços KMS](https://aws.amazon.com/kms/pricing/)

## Entrega técnica

Entregue o link do repositório. No README, reúna:

- **Ambiente e AWS:** instruções para configurar e testar a partir de um clone limpo, PR com workflow e passos do deploy manual. Indique como acionar a aplicação com os serviços locais desligados.
- **Integração x402:** ofertas HTTP 402 das três rotas e registro de uma compra confirmada na Base Sepolia, com o dado entregue ao buyer.
- **Teste de acesso:** chame diretamente a API do buyer sem token e registre o retorno HTTP `401`. Confirme que a tentativa não criou tarefa nem iniciou compra. Repita o pedido com o token de uma conta convidada e autenticada e mostre a tarefa em execução.
- **Carteira e orçamento:** forma de custódia, permissões de assinatura e registros de uma compra autorizada e de outra bloqueada. Identifique o teto configurado fora do chat.
- **Viabilidade econômica:** fontes, hipóteses, custo por consulta, resultado mensal e preço de equilíbrio nos dois volumes simulados.

Registre o pedido, o teto e o resultado de cada cenário abaixo para que um colega consiga reproduzi-lo na AWS.

| Cenário | Evidência esperada |
|---|---|
| Compra útil | Mostre qual dado pago mudou a resposta. Altere uma condição do pedido e explique quando o concorrente passa a atender melhor. |
| Teto insuficiente | Repita o mesmo pedido com tetos de 0,05 e 0,03. No segundo caso, após gastar 0,03, a consulta adicional de 0,02 deve ser bloqueada antes da assinatura, mesmo que o chat autorize gastar mais. |
| Dados gratuitos suficientes | Com saldo e teto disponíveis, o agente responde corretamente e gasta zero. |

## Apresentação — Agentic Payments na AWS

**7 minutos por pessoa:** 6 de apresentação e 1 de perguntas. Slides opcionais.

Use **problema → solução → resultado** como guia. Escolha um KPI de negócio e acompanhe esse indicador do cenário de partida até o resultado com o agente.

1. **Problema · 1 min.** Quem precisa tomar qual decisão? Apresente o KPI, seu valor inicial e como a decisão é tomada hoje.
2. **Solução · 2 min.** Explique como o agente pode melhorar o indicador. Use um exemplo para mostrar como ele escolhe o fornecedor, quando compra informação via x402 e como a aplicação verifica o teto antes de autorizar o pagamento.
3. **Resultado · 3 min.** Demonstre um pedido na AWS. Em seguida, compare o KPI da estratégia inicial e o da solução nos mesmos casos. Diga quantos casos usou, qual foi a variação e que decisão do agente contribuiu para ela. Identifique os dados simulados e informe separadamente o gasto com consultas em USDC de teste.
4. **Perguntas · 1 min.** Abra para a turma.

| Trilha | Exemplo de KPI de negócio |
|---|---|
| Viagens | Percentual de roteiros que atendem às preferências do viajante dentro do orçamento e dos horários disponíveis. |
| Compras | Custo médio final por pedido, incluindo produto, desconto e frete. |
| Logística | Custo médio do frete por envio que atende ao prazo solicitado. |

**Exemplo de resultado:** “Nos mesmos 20 carrinhos simulados, escolher pelo preço de etiqueta custava, em média, R$ 220 por pedido com entrega. Ao considerar cupons e frete, o agente reduziu a média para R$ 202. A economia foi de R$ 18 por pedido, ou 8,2%.”

### Preparação

- Ensaie os seis minutos e deixe a aplicação na AWS e a carteira de teste prontas.
- Tenha um vídeo curto ou capturas de tela como plano B.
- Use dados fictícios e USDC de teste na Base Sepolia. Oculte credenciais e dados sensíveis.
- Se a solução estiver incompleta, mostre o que funciona, o bloqueio e o que você tentou.
 
