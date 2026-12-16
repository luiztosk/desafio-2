# Acceptance scenarios: commit schema, checkout oracle and deterministic evaluation.
# Sources: docs/plans/04-benchmark-evaluation.md, docs/plans/05-repo-improvement-plan.md
# A.4/B.8/C.2/C.3/C.5/C.7/C.8/C.11, docs/plans/09-test-plan.md 3.1,
# docs/plans/60-per-store-pricing.md section 5 (amended literals, Q4),
# docs/adr/0001-commit-order-not-show-result.md (commit carries no prices;
# the oracle is the sole source of price truth).
# Catalog fixtures (Plan 60 per-store pricing, section 5 re-freeze):
# fone-xyz china_store 175.14 BRL, libre_store 182.01 BRL, mara_stores 216.53 BRL;
# fone-abc china_store 157.20 BRL, libre_store 175.70 BRL, mara_stores 125.04 BRL (electronics).
# Fixture: prod_2005hw904 hardware at mara_stores 42.79 BRL (ACC-062).
# Fixture: ELETRO10 libre_store electronics 10 percent minimum 100.00, prod_2003hw286 hardware leg at libre_store 806.89 BRL (ACC-043).
# Coupons: PRIMEIRA30 libre_store 10 percent first-purchase-only minimum 100;
# DESCONTO20 mara_stores 15 percent minimum 200.
# amended-by-human-freeze 2026-12-16 (Plan 77 §23) — tool renamed
# closing tool renamed to commit_offer (mechanical only, semantics unchanged).

Feature: Commit without prices, oracle pricing and deterministic evaluation
  As an evaluator
  I want prices computed only by the checkout oracle from the commit plus invocation state
  So that the agent cannot influence the measured price by reporting one

  Background:
    Given the catalog prices are fone-xyz china_store 175.14 BRL, libre_store 182.01 BRL, mara_stores 216.53 BRL and fone-abc china_store 157.20 BRL, libre_store 175.70 BRL, mara_stores 125.04 BRL
    And shipping is base plus per-km times postal code distance: china_store base 5.00 per km 0.03, libre_store base 8.00 per km 0.05, mara_stores base 0.00 per km 0.00 with standard free at or above 150.00 BRL; distances are 01310-000 = 5.0 km and 01001-000 = 1.0 km; express costs the same shipping price as standard, cart weight does not change shipping, and pickup is free

  @ACC-035
  Scenario: Pickup with no coupon prices at the catalog price
    Given a commit of fone-xyz from libre_store with no coupon
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 182.01 BRL

  @ACC-036
  Scenario: A first-purchase coupon that applies reduces the oracle subtotal
    Given a commit of fone-xyz from libre_store with coupon PRIMEIRA30
    And the customer profile records first purchase at libre_store
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 163.81 BRL

  @ACC-037
  Scenario: A first-purchase-only coupon is ignored without a first purchase
    Given a commit of fone-xyz from libre_store with coupon PRIMEIRA30
    And the customer profile records no first purchase
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 182.01 BRL

  @ACC-038
  Scenario: A coupon is ignored at a store it does not belong to
    Given a commit of fone-xyz from mara_stores with coupon PRIMEIRA30
    And the customer profile records first purchase at mara_stores
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 216.53 BRL

  @ACC-039
  Scenario: A coupon is ignored below its minimum cart total
    Given a commit of fone-abc from mara_stores with coupon DESCONTO20
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 125.04 BRL

  @ACC-040
  Scenario: A coupon applies at its minimum cart total boundary
    Given a commit of fone-xyz from mara_stores with coupon DESCONTO20
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 184.05 BRL

  @ACC-041
  Scenario Outline: Distance-based shipping is added by the oracle
    Given a commit of fone-xyz from <store> with no coupon
    And shipping method <method> and postal code <postal_code> in the invocation state
    When the oracle computes the final price
    Then the final price is <expected> BRL

    Examples:
      | store        | method   | postal_code | expected |
      | china_store  | standard | 01310-000   | 180.29   |
      | libre_store  | standard | 01310-000   | 190.26   |
      | china_store  | standard | 01001-000   | 180.17   |
      | libre_store  | standard | 01001-000   | 190.06   |
      | china_store  | express  | 01310-000   | 180.29   |
      | libre_store  | express  | 01310-000   | 190.26   |
      | mara_stores  | standard | 01310-000   | 216.53   |

  @ACC-042
  Scenario: LojasMara standard shipping is free at the 150 BRL threshold
    Given a commit of fone-xyz from mara_stores with no coupon
    And shipping method standard and postal code 01310-000 in the invocation state
    When the oracle computes the final price
    Then the final price is 216.53 BRL

  @ACC-062
  Scenario: LojasMara standard shipping is paid below the 150 BRL threshold
    Given the fixture product prod_2005hw904 (Logitech M170 Wireless Mouse) priced 42.79 BRL and available at mara_stores
    And a commit of prod_2005hw904 from mara_stores with no coupon
    And shipping method standard and postal code 01310-000 in the invocation state
    When the oracle computes the final price
    Then the final price is 62.79 BRL

  @ACC-043
  Scenario: A category-restricted coupon applies only to its category
    Given the coupon ELETRO10 for libre_store restricted to the electronics category at 10 percent with a 100.00 BRL minimum
    And a commit of fone-xyz from libre_store carrying ELETRO10
    And pickup in the invocation state
    When the oracle computes the final price
    Then the final price is 163.81 BRL
    And a commit of prod_2003hw286 (Kingston NV3 1TB SSD, hardware category, 806.89 BRL, available at libre_store) from libre_store carrying ELETRO10 with pickup receives no discount and its final price is 806.89 BRL

  @ACC-044
  Scenario: OrderCommit accepts only store, product_id and an optional coupon_code
    When a commit is built with store, product_id and no coupon
    Then it is valid and the coupon_code is null
    And when a coupon_code is provided it is kept as the only optional field

  @ACC-045
  Scenario: OrderCommit rejects price, shipping and postal code fields
    When a commit payload includes any of final_price, shipping_cost, shipping_method or postal_code
    Then validation fails
    And no commit artifact is produced from that payload

  @ACC-046
  Scenario: CaseMetadata enforces its closed key and value sets
    Given a benchmark case metadata payload
    When it contains an unknown key
    Then case loading fails
    And a decision_driver outside price, coupon, shipping, tie and free_sufficient fails
    And a store_scenario outside china_libre_mara, libre_store and mara_stores fails

  @ACC-047
  Scenario: RunResult requires every field of a unified run
    Given a run result missing any of output, trajectory, invocation_state, agent_state, commits, spend_usdc or blocked_calls
    When the result is validated
    Then validation fails

  @ACC-048
  Scenario: The evaluator passes when oracle prices match within one cent
    Given a trajectory whose last commit prices at the expected oracle price for the same invocation state
    When the deterministic evaluator runs
    Then it passes with score 1.0
    And the comparison used the oracle for both prices, never an agent-reported price

  @ACC-049
  Scenario: The evaluator fails explicitly when the agent never commits
    Given a trajectory with no commit_offer call
    When the deterministic evaluator runs
    Then it fails stating the agent never called commit_offer

  @ACC-050
  Scenario: The evaluator fails on a price mismatch above tolerance
    Given the expected commit is the ACC-041 china_store standard commit for postal code 01310-000 and the actual last commit is the ACC-041 libre_store standard commit for the same postal code and invocation state
    When the deterministic evaluator runs
    Then it fails and reports the expected and actual final prices

  @ACC-051
  Scenario: Benchmark cases and tool profiles are well formed
    Given the seven mapped benchmark cases
    Then every case loads with valid metadata, a known store scenario and a known decision driver
    And every case has an expected commit
    And the five profiles are public_only, plus_aggregator, plus_applicable, plus_shipping and all
    And public_only has no paid tools while all contains exactly the three paid tools

  @ACC-052
  Scenario: Reported spend comes from the ledger, not from counting trajectory calls
    Given a run whose ledger settled 0.04 USDC of a 0.06 USDC cap
    When the run result is produced
    Then spend_usdc is 0.04 derived from cap minus ledger remaining
    And blocked calls are counted from the cancelled trajectory entries
