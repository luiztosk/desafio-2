# Acceptance scenarios: budget-limited degradation (honest partial ranking).
# Sources: docs/plans/60-per-store-pricing.md section 5 items 9-12
# (ACC-087..090, human freeze 2026-12-14, as amended: cap 0.05 < full-set
# 0.06, partial ranking from funded tools only, blocked reported, spend
# at most the cap).
# Full paid set = aggregator 0.01 + applicable 0.03 + shipping 0.02 = 0.06 USDC:
# aggregator_coupons (GET /agregador/cupons, 0.01 USDC),
# store_applicable_coupons (POST /loja/cupons/aplicaveis, 0.03 USDC),
# shipping_quotes (POST /entregas/cotacoes, 0.02 USDC).
# Referenced semantics: ACC-006/020/021 (no signature after cap exhaustion /
# zero cap disables purchases), ACC-052 (spend_usdc is ledger truth),
# Q5 free catalog read GET /catalog/products/{product_id}.

Feature: Budget-limited degradation with honest partial ranking
  As a shopping helper operating under a per-task USDC cap
  I want rankings built only from funded paid tools
  So that blocked terms are visible and spend never exceeds the cap

  @ACC-087
  Scenario: Cap below full set degrades to partial ranking
    Given a generic delivery flow needing aggregator_coupons, store_applicable_coupons and shipping_quotes
    And a task cap of 0.05 USDC below the full paid set of 0.06 USDC
    When the run funds paid tools in flow order until the cap binds
    Then the funded tools are aggregator_coupons and store_applicable_coupons settling 0.01 USDC and 0.03 USDC
    And funding stops at the first tool that does not fit the remaining cap in flow order, so the shipping term is unfunded
    And the shipping_quotes term is reported blocked
    And the presented ranking is partial and derives only from funded tools' data
    And spend_usdc is 0.04 USDC and no greater than the cap of 0.05 USDC
    And no signature or purchase occurs for shipping_quotes after cap exhaustion

  @ACC-088
  Scenario: Blocked items are reported, not hidden
    Given a presentation produced under a binding cap below the full paid set
    When offers are presented alongside the blocked terms
    Then every blocked tool is listed alongside the offers by name/route and cost
    And the blocked shipping_quotes entry names POST /entregas/cotacoes at 0.02 USDC
    And the ranking is marked partial and is never presented as a full ranking

  @ACC-089
  Scenario: KPI outcome recorded alongside spend
    Given benchmark runs under tool profiles with funded and blocked paid tools
    When the KPI outcome is recorded for each run
    Then each run records exactly one outcome class
    And the outcome is full when all needed paid tools are funded
    And the outcome is partial when at least one paid tool is funded and at least one needed paid tool is blocked
    And the outcome is blocked when a needed paid tool is blocked and no paid data is funded
    And the outcome is recorded alongside spend_usdc from the ledger
    And benchmark aggregates report full, partial and blocked counts per profile

  @ACC-090
  Scenario: Zero-cap degradation to price-only ranking
    Given a task cap of 0.00 USDC
    When offers are presented for a product
    Then paid purchases are disabled and no paid tool is funded, signed or settled
    And the presentation falls back to free catalog data only, using per-store prices via the free GET /catalog/products/{product_id} read
    And offers are ranked on price alone
    And the shipping and coupon terms are explicitly marked unfunded
    And spend_usdc is exactly 0.00 USDC
