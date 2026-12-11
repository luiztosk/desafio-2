# Acceptance scenarios: state layers (invocation state vs agent state).
# Sources: docs/plans/02-postal-code-state-and-agent.md,
# docs/plans/05-repo-improvement-plan.md A.2/B.4/C.3,
# docs/adr/0002-cap-in-dynamodb-not-invocation-state.md.
# Terminology (user clarification, 2026-12-10): one invocation == one task ==
# one chat turn. A session contains many tasks in sequence; there are no
# multi-turn tasks. Ending a turn (answer or clarification request) ends the
# task; the shopper's next message starts a new task in the same session.
# Account configuration (postal code, per-turn spending, shipping method,
# customer profile) is set in the user interface config panel, stored per
# profile/account, and re-read fresh by the backend for every task.

Feature: User configuration and product lock live in separate state layers
  As the backend
  I want postal code, per-turn spending and customer profile injected fresh per task
  And product decisions locked durably in agent state for the whole session
  So that neither source of truth drifts from the other

  @ACC-008
  Scenario: Postal code, shipping method and profile are re-read from account settings on every task
    Given the config panel settings for the account store postal code 01310-000, shipping method standard, per-turn spending 0.05 USDC and first purchase at TiendaLibre only
    When a chat turn starts in an existing session
    Then the invocation state for that task carries that postal code, shipping method and customer profile
    And the postal code and customer profile are not written to agent state
    And the backend applies the configured per-turn spending as this task's cap
    And when the postal code changes in the config panel the next task uses the new postal code without a new session

  @ACC-009
  Scenario: Missing postal code is reported by the checkout context tool without writing state
    Given the user has not configured a postal code in the config panel
    When the agent reads the checkout context from the invocation state
    Then the result reports a null postal code and the error "User has not configured a postal code yet."
    And no state is written by the read

  @ACC-010
  Scenario: Committing locks product, store and coupon in agent state across turns
    Given a session with no product lock
    When the agent commits fone-xyz from libre_store with coupon PRIMEIRA30
    Then agent state holds product_id fone-xyz, locked store libre_store and coupon_code PRIMEIRA30
    And the lock is still present on the next turn of the same session
    When the agent commits another product
    Then the lock values are overwritten by the new commit

  @ACC-011
  Scenario: Clearing the product lock keeps the conversation and the user configuration
    Given a locked product in a session with conversation history
    And account settings with a configured postal code
    When in a later turn the shopper asks for another product and the agent clears the product lock
    Then product_id, locked store and coupon_code are cleared
    And the conversation history is preserved
    And the postal code is still available from account settings on the next task

  @ACC-012
  Scenario: A new session loses history and lock but user configuration survives
    Given a session with conversation history and a locked product
    When the shopper starts a new session
    Then the conversation history and the product lock are gone
    And the first task of the new session receives the postal code, shipping method, customer profile and per-turn spending from the account config panel again

  @ACC-013
  Scenario: Invocation state carries identity and configuration but never the spend cap
    Given the backend builds the invocation state for a chat turn
    Then it contains user_id, task_id, user_postal_code, shipping_method, customer_profile and usage_limits
    And it does not contain any spend cap value
    And a message asking to raise the cap does not change the cap stored for the running task

  @ACC-014
  Scenario: First purchase is tracked per store in the customer profile
    Given the customer profile is first purchase at libre_store only
    When the invocation state is built
    Then customer_profile records first purchase for libre_store and for no other store
    And the customer profile is injected via invocation state and never written to agent state
