
ChinaStore
    - frete lento (gratis)
    - preço baixo + ICMS

TiendaLibre
    - frete rapido (pago)
    - preço mais alto
    
LojasMara
    - frete pago lento
    - preço alto
    - cupons maiores
    
# Premissas

1. Os cupons são públicos com os seguintes marcadores:
    1. `total_minimo_compra` valem a partir de tal valor de carrinho
    2. `categoria_catalogo` valem somente para uma categoria de produto
    3. `primeira_compra` valem somente para a primeira compra do CPF

2. As ofertas das lojas, frete por kg + km, CEP/distancia são dados conhecidos (API agregada por terceiro)
    1. produto: nome, categoria, preço, kg
    2. frete: loja, preço / (kg + km)
    3. CEP: cliente informa, API informa da loja, BrasilAPI informa distancia_km (linha reta)

3. O cliente informa se é primeira compra

4. não realizamos a compra (apenas informamos ao cliente)

5. o cliente ou agente paga por consulta (carteira crypto)


# Fluxo

0. Formulario inicial: 
    0. produto e marca (modelo exato de preferencia)
    1. retirada (gratis) ou entrega
    2. CEP cliente 
    3. primeira compra em alguma destas lojas?

2. Agente consulta API lojas (gratis) e confirma modelo exato

3. Agente consulta /agregador/cupons e faz estimativa

4. Agente consulta /entregas/cotacoes para as melhores (ex. <3) ofertas 

5. Agente confirma melhor oferta em /loja/cupons/aplicaveis

## fork: loja especifica

3. (pula)
