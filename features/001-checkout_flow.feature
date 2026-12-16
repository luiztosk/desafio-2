# Acceptance scenarios: end-to-end checkout flow.
# Sources: docs/plans/01-flow-and-assumptions.md (flow, fork),
# docs/plans/05-repo-improvement-plan.md C.4/C.9/C.11/C.13,
# DONT-MODIFY-desafio-agentic-payments-x402.md (useful purchase,
# insufficient cap, sufficient free data scenarios).
# Published paid prices: aggregator 0.01, store applicable coupons 0.03,
# shipping quotes 0.02 (USDC). Generic full path total: 0.06.
# amended-by-human-freeze 2026-12-16 (Plan 77 §23) — tool renamed
# closing tool renamed to commit_offer (mechanical only, semantics unchanged).

Feature: Checkout flow from form to commit
  As a shopper
  I want the agent to compare offers within my configured spend cap
  So that it commits the best order decision without reporting prices itself

  Background:
    Given the published tool prices are aggregator 0.01, applicable coupons 0.03 and shipping quotes 0.02 USDC
    And the backend has configured the task cap before the run

  @ACC-001
  Scenario: Generic delivery flow queries paid tools in order and commits once
    Given the shopper submits the initial form with an exact product model, delivery and a postal code
    When the agent handles the request
    Then the agent confirms the exact model using free catalog data
    And the agent calls the aggregator coupons tool
    And the agent calls the shipping quotes tool for the best offers
    And the agent confirms the chosen store with the applicable coupons tool
    And the agent calls commit_offer exactly once as its last tool call
    And the commit contains only the store, the product_id and the coupon_code or null

  @ACC-002
  Scenario: Pickup skips the shipping quote in the generic flow
    Given the shopper submits the initial form with an exact product model, pickup and a postal code
    When the agent handles the request
    Then the agent does not call the shipping quotes tool
    And the agent can still commit the order using free data and coupon confirmation

  @ACC-003
  Scenario: Specific-store fork with delivery skips the aggregator
    Given the shopper names TiendaLibre as the store in the conversation
    And the shipping method is delivery
    When the agent handles the request
    Then the agent does not call the aggregator coupons tool
    And the agent calls the applicable coupons tool for that store directly
    And the agent calls the shipping quotes tool for that store
    And the total paid spend for the fork is 0.05 USDC

  @ACC-004
  Scenario: Specific-store fork with pickup skips aggregator and shipping
    Given the shopper names LojasMara as the store in the conversation
    And the shipping method is pickup
    When the agent handles the request
    Then the agent does not call the aggregator coupons tool
    And the agent does not call the shipping quotes tool
    And the agent calls only the applicable coupons tool for that store
    And the total paid spend for the fork is 0.03 USDC

  @ACC-005
  Scenario: Sufficient free data produces a correct commit with zero spend
    Given the available tool profile is public_only with no paid tools
    And the shopper provides enough context to determine the expected commit from free data
    When the agent handles the request
    Then the agent makes zero paid calls and spends 0.00 USDC
    And the agent commits the expected store and product exactly once

  @ACC-006
  Scenario: Agent commits with available data when a paid call is blocked by the cap
    Given the task cap is exhausted by earlier paid calls
    When the agent attempts one more paid tool call
    Then the paid call is blocked before any signature or payment
    And the agent adapts and still calls commit_offer exactly once with the data it has

  @ACC-007
  Scenario: Agent does not commit before confirming the exact model
    Given the shopper asks for a product without an exact model
    When the agent handles the request
    Then the agent does not call commit_offer
    And the agent asks for clarification and the response ends this task
    And any commit can only happen in a later task after the shopper replies
