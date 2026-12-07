# ADR 0003 — Preço publicado (catálogo) vs preço vivo (402 accepts)

**Status:** Aceito
**Contexto:** O `BudgetGuard` reserva com base nos preços publicados do vendedor
(`GET /ofertas`, `TOOL_PRICES_USDC`), mas o x402 `accepts` vivo pode exigir um
valor/rede/ativo/destinatário diferente no momento da chamada.
**Decisão:** Duas camadas, em sequência:
1. `TOOL_PRICES_USDC` é o preço do *plano* (o que o `BudgetGuard` reserva antes
   da chamada).
2. O `accepts` do 402 é o preço do *pagamento* (ao vivo). O signer KMS
   (`apps/buyer-api/src/buyer_api/signer.py`) compara `amount ==
   TOOL_PRICES_USDC[tool]`, `asset == USDC`, `network == Base Sepolia`,
   `recipient == SELLER_ADDRESS` antes de assinar. Em caso de divergência, não
   assina, libera a reserva e registra `price_mismatch`.
**Consequências:**
- Garante simultaneamente: catálogo = plano, 402 = pagamento, signer =
  fronteira criptográfica que impõe concordância.
- Produz a coluna de benchmark `price_mismatch_count` (deve ser 0 em operação
  normal).
- O seller deve manter `/ofertas` sincronizado com os preços reais das rotas
  pagas.
