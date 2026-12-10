# ADR 0003 — Published price (catalog) vs live price (402 accepts)

**Status:** Accepted
**Context:** The `BudgetGuard` reserves based on the seller's published prices
(`GET /offers`, `TOOL_PRICES_USDC`), but the live x402 `accepts` may require a
different amount/network/asset/recipient at the moment of the call.
**Decision:** Two layers, in sequence:
1. `TOOL_PRICES_USDC` is the price of the *plan* (what the `BudgetGuard` reserves before
   the call).
2. The `accepts` of the 402 is the price of the *payment* (live). The KMS signer
   (`apps/buyer-api/src/buyer_api/signer.py`) compares `amount ==
   TOOL_PRICES_USDC[tool]`, `asset == USDC`, `network == Base Sepolia`,
   `recipient == SELLER_ADDRESS` before signing. On divergence, it does not
   sign, releases the reservation and records `price_mismatch`.
**Consequences:**
- Guarantees simultaneously: catalog = plan, 402 = payment, signer =
  cryptographic boundary that enforces agreement.
- Produces the benchmark column `price_mismatch_count` (must be 0 in normal
  operation).
- The seller must keep `/offers` synchronized with the real prices of the paid
  routes.
