# ADR 0001 — commit_order carrega apenas decisões de agente (sem preços)

**Status:** Aceito
**Contexto:** O plano 04 (`docs/plans/04-benchmark-avaliacao.md`) originalmente usava uma `show_result`
tool que levava `final_price` e `shipping_cost` reportados pelo agente. Isso
permite que o agente "minta" o preço para vencer a avaliação, e acopla a
avaliação ao que o agente diz, e não ao que o sistema realmente cobraria.
**Decisão:** A tool de commit se chama `commit_order` e aceita apenas
`store`, `product_id` e `coupon_code` (canon: `packages/shared-python/src/shared_python/schemas.py`, `OrderCommit`).
Preços e frete são computados exclusivamente pelo checkout oracle
`compute_final_price(commit, invocation_state)` (`oracle.py`), que é a
única fonte de verdade de preço. O avaliador compara preços produzidos pelo
oracle, não preços reportados pelo agente.
**Consequências:**
- O agente não pode inflar/deflacionar o preço para enganar a avaliação.
- O avaliador precisa do `invocation_state` da execução (CEP, shipping) para
  recomputar o preço do commit.
- `show_result` está aposentado; todos os planos que a referenciam são
  supersedidos por `docs/plans/04-benchmark-avaliacao.md`.
