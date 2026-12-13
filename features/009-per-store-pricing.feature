# Acceptance scenarios: per-store pricing and best-offer ranking.
# Sources: docs/plans/60-per-store-pricing.md section 5 (ACC-079..086,
# human freeze Q4 2026-12-13) and section 3.4 (Q6 tie rule: present both).
# Catalog fixtures (per-store BRL literals, Plan 60 section 2.3):
# fone-xyz china_store 175.14, libre_store 182.01, mara_stores 216.53;
# prod_2005hw904 mara_stores 42.79; prod_1004el730 libre_store only.
# Coupons: PRIMEIRA30 libre_store 10 percent first-purchase-only minimum 100;
# DESCONTO20 mara_stores 15 percent minimum 200.

Feature: Per-store pricing and best-offer presentation
  As a shopping helper
  I want offers ranked by per-store price plus shipping and coupons
  So that the presented best offer reflects the cheapest final total

  @ACC-079
  Scenario: Price decides pickup ranking
    Given pickup in the invocation state
    When offers are ranked for fone-xyz
    Then the winning offer is china_store with total 175.14 BRL
    And the offer for libre_store totals 182.01 BRL
    And the offer for mara_stores totals 216.53 BRL

  @ACC-080
  Scenario: Price beats shipping
    Given shipping method standard and postal code 01310-000 in the invocation state
    When offers are ranked for fone-xyz
    Then the winning offer is china_store with total 180.29 BRL
    And the offer for mara_stores totals 216.53 BRL with shipping 0.00 BRL

  @ACC-081
  Scenario: Coupon flips the winner
    Given the customer profile records first purchase at libre_store
    And pickup in the invocation state
    When offers are ranked for fone-xyz with coupon PRIMEIRA30 at libre_store
    Then the winning offer is libre_store with total 163.81 BRL
    And the offer for china_store totals 175.14 BRL

  @ACC-082
  Scenario: Coupon eligibility is per-store
    Given a commit of fone-xyz from mara_stores with coupon DESCONTO20
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 184.05 BRL
    And the same product from china_store with coupon DESCONTO20 ignored below its minimum prices at 175.14 BRL

  @ACC-083
  Scenario: LojasMara threshold on per-store price
    Given the fixture product prod_2005hw904 (Logitech M170 Wireless Mouse) priced 42.79 BRL and available at mara_stores
    And a commit of fone-xyz from mara_stores with no coupon
    And shipping method standard and postal code 01310-000 in the invocation state
    When the oracle computes the final price
    Then the final price is 216.53 BRL
    And a commit of prod_2005hw904 from mara_stores with no coupon and standard shipping to 01310-000 prices at 62.79 BRL

  @ACC-084
  Scenario: Tied totals present both offers
    Given pickup in the invocation state
    And the tie fixture product tied-fone priced 100.00 BRL at china_store and libre_store
    When offers are ranked for tied-fone
    Then both tied offers are presented flagged tied in canonical order with total 100.00 BRL

  @ACC-085
  Scenario: Unknown store for product raises
    Given a commit of prod_1004el730 from china_store with no coupon
    And pickup in the invocation state
    When the oracle computes the final price
    Then the oracle raises ValueError and returns no price

  @ACC-086
  Scenario: Agent-reported price ignored, oracle recomputes per-store
    Given a commit of fone-xyz from libre_store with no coupon
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price 182.01 BRL is recomputed from the commit and the libre_store catalog price
