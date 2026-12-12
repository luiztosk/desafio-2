# Acceptance scenarios: seller x402 contract and buyer signer.
# Sources: docs/plans/05-repo-improvement-plan.md A.5/C.12,
# docs/plans/09-test-plan.md 3.3/3.4, docs/adr/0003-static-price-catalog-vs-live-402.md,
# DONT-MODIFY-desafio-agentic-payments-x402.md (x402 v2 on Base Sepolia;
# x402 clients query offers and pay without Cognito login).
# Route paths below are challenge-mandated verbatim contracts.

Feature: Seller x402 offers, payment-required responses and buyer signer
  As an x402 client without agent login
  I want free published offers and exact 402 terms per paid route
  And as the buyer I want the signer to refuse any divergent live terms

  Background:
    Given the seller network is eip155:84532, the asset is the Base Sepolia USDC contract 0x036CbD53842c5426634e7929541eC2318f3dCF7e and the offers currency is USDC, and the seller address is configured
    And published prices are 0.01 for /agregador/cupons, 0.03 for /loja/cupons/aplicaveis and 0.02 for /entregas/cotacoes

  @ACC-025
  Scenario: Free offers list the three paid routes without authentication
    When an unauthenticated client calls GET /offers
    Then the response is 200 with no login required
    And it lists the three challenge routes with prices 0.01, 0.03 and 0.02 USDC
    And each route entry includes its price, coverage and refresh information
    And the response reports currency USDC, network eip155:84532 and the configured seller address

  @ACC-026
  Scenario Outline: Unpaid paid routes return 402 terms matching the published offers
    When an unauthenticated client calls <route> without an X-PAYMENT header
    Then the response is HTTP 402 with x402 version 2 and error "Payment required"
    And the accepts entry has scheme exact, network eip155:84532, asset 0x036CbD53842c5426634e7929541eC2318f3dCF7e, amount <amount> and pay_to the seller address and extra with name USDC and version 2

    Examples:
      | route                  | amount |
      | /agregador/cupons      | 10000  |
      | /loja/cupons/aplicaveis | 30000  |
      | /entregas/cotacoes     | 20000  |

  @ACC-027
  Scenario Outline: Paid routes return their resource after a valid payment header
    When a client whose X-PAYMENT proof the facilitator verified for this route's exact amount, asset, network and recipient calls <route>
    Then the response is 200 with the <resource>

    Examples:
      | route                   | resource                                                                 |
      | /agregador/cupons       | coupon list with store, code, discount_pct, valid_until and first_purchase_only |
      | /loja/cupons/aplicaveis | best_coupon, subtotal_after_discount and rules_applied for the cart            |
      | /entregas/cotacoes      | shipping options with method, cost and eta_days for the store                    |

  @ACC-028
  Scenario: An empty payment header is treated as unpaid
    When a client calls a paid route with an empty X-PAYMENT header
    Then the response is HTTP 402 and no resource is returned

  @ACC-029
  Scenario: Applicable coupons confirm the first-purchase coupon for the cart
    Given a cart with one fone-xyz whose price is 200.00 BRL
    And the customer profile records first purchase at libre_store
    When the buyer pays for POST /loja/cupons/aplicaveis for libre_store
    Then the best coupon is PRIMEIRA30 and the subtotal after discount is 180.00 BRL

  @ACC-030
  Scenario Outline: Applicable coupons apply the category coupon without first purchase and return no coupon when no rule matches
    Given a cart with one <product_id> whose price is <price> BRL
    And the customer profile records no first purchase at <store>
    When the buyer pays for POST /loja/cupons/aplicaveis for <store>
    Then the best coupon is <best_coupon> and the subtotal after discount is <subtotal> BRL

    Examples:
      | product_id     | price   | store       | best_coupon | subtotal |
      | fone-xyz       | 200.00  | libre_store | ELETRO10    | 180.00   |
      | prod_2003hw286 | 1000.00 | libre_store | null        | 1000.00  |

  @ACC-031
  Scenario: Signer signs exactly once when the live terms match the reserved price and the config
    Given a shipping quotes reservation of 0.02 USDC
    And a 402 accepts entry with scheme exact, amount 20000, asset 0x036CbD53842c5426634e7929541eC2318f3dCF7e, network eip155:84532 and pay_to the seller address
    When the buyer builds the x402 payment header with a fake KMS client
    Then verification passes and exactly one KMS sign call produces the signature

  @ACC-032
  Scenario Outline: Signer refuses divergent live terms before signing
    Given a shipping quotes reservation of 0.02 USDC
    And a 402 accepts entry with scheme exact, amount <amount>, asset <asset>, network <network> and pay_to <pay_to>
    When the buyer verifies the accepts entry
    Then a price mismatch error is raised
    And no KMS sign call is made

    Examples:
      | amount | asset | network     | pay_to            |
      | 99999  | 0x036CbD53842c5426634e7929541eC2318f3dCF7e | eip155:84532 | the seller address |
      | 20000  | USDT  | eip155:84532 | the seller address |
      | 20000  | 0x036CbD53842c5426634e7929541eC2318f3dCF7e | eip155:1    | the seller address |
      | 20000  | 0x036CbD53842c5426634e7929541eC2318f3dCF7e | eip155:84532 | a different address |
      | 20000 | USDC | eip155:84532 | the seller address |

  @ACC-033
  Scenario: Signer refuses accepts with no exact scheme requirement
    Given a paid tool reservation
    And a 402 accepts list containing no exact scheme entry
    When the buyer verifies the accepts entry
    Then a price mismatch error is raised and no KMS sign call is made

  @ACC-034
  Scenario: A mismatched payment charges nothing and releases the reservation
    Given a reserved paid call whose live 402 amount diverges from the published price
    When the paid tool flow runs
    Then no payment is signed or sent
    And the reservation is released so the remaining balance is restored
    And the mismatch is recorded for the benchmark price_mismatch count

  @ACC-063
  Scenario Outline: Forged or mismatched payment proofs are rejected before the resource
    When a client calls <route> with an X-PAYMENT header that is <defect>
    Then the response is HTTP 402
    And no resource data is returned

    Examples:
      | route                   | defect                                          |
      | /entregas/cotacoes      | not facilitator-verified (forged or tampered)   |
      | /entregas/cotacoes      | verified for a different amount                 |
      | /agregador/cupons       | verified for a different asset                  |
      | /loja/cupons/aplicaveis | verified for a different recipient              |

  @ACC-064
  Scenario: A payment proof cannot be replayed for a second resource
    Given an X-PAYMENT proof the facilitator accepted once for a paid route
    When the same proof is presented again for the same route
    Then the response is HTTP 402
    And the resource is not delivered a second time

  @ACC-065
  Scenario: Signer refuses when the reserved amount diverges from the published price
    Given a shipping quotes reservation recorded at 0.03 USDC while the published price is 0.02 USDC
    And a 402 accepts entry matching the published price of 20000, asset 0x036CbD53842c5426634e7929541eC2318f3dCF7e, network eip155:84532 and pay_to the seller address
    When the buyer verifies the accepts entry against the reservation
    Then a price mismatch error is raised
    And no KMS sign call is made
