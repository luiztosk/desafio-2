# Acceptance scenarios: buyer access control on the regular chat endpoint.
# Sources: docs/plans/05-repo-improvement-plan.md D.1/D.3, docs/plans/09-test-plan.md
# 3.4, DONT-MODIFY-desafio-agentic-payments-x402.md (access test: call the buyer
# API without a token and record HTTP 401 with no purchase started; repeat with
# an invited authenticated token).
# Endpoint contract (user decision, 2026-12-10): there are no task-management
# endpoints. The buyer exposes the regular chat endpoint POST /chat; each chat
# message is one turn (one task): the shopper sends a request, the agent thinks,
# calls tools within the per-turn spending limit, and returns one response.
# Authentication (Cognito bearer token) is validated on every turn and on every
# config-panel save. Per-turn spending is an account setting from the config
# panel; the backend copies it into the turn's ephemeral ledger record before
# tools run, and the agent plans its tool use inside that limit. When panel
# spending changes take effect is frozen once in ACC-060.
# The buyer FastAPI application is a Phase 4 deliverable (plan 08 section 2.2);
# every scenario in this file is pending until that subphase creates it.

Feature: Chat endpoint access control and per-turn execution
  As an invited user
  I want only authenticated chat turns and settings saves to run the buyer
  So that anonymous or other-account calls never start a purchase

  @ACC-053
  Scenario: A chat turn without a token is rejected with no side effects
    When an unauthenticated client posts a message to POST /chat
    Then the response is HTTP 401
    And no agent turn runs and no tool call, reservation or payment happens

  @ACC-054
  Scenario: A chat turn with an invalid token is rejected with no side effects
    When a client posts a message to POST /chat with an invalid bearer token
    Then the response is HTTP 401
    And no agent turn runs and no tool call, reservation or payment happens

  @ACC-055
  Scenario: An invited authenticated user runs one turn under the configured per-turn spending
    Given Cognito signup is invite-only and the user was invited
    And the config panel per-turn spending for the account is 0.05 USDC
    When the authenticated client posts a message to POST /chat
    Then one agent turn runs and its response is returned when the turn ends
    And the backend has copied the configured per-turn spending into this turn's ledger record before any tool runs

  @ACC-056
  Scenario: Saving config panel settings requires authentication and stores them per account
    Given existing config panel settings for an account
    When an unauthenticated client attempts to save new postal code or per-turn spending settings
    Then the response is HTTP 401 and the stored settings are unchanged
    When the authenticated account owner saves new settings through the config panel
    Then the new settings are stored for that account only
    And chat messages themselves never change stored settings or any turn cap

  @ACC-057
  Scenario: A chat turn builds its invocation state fresh from claims and account settings
    Given an authenticated user with postal code, shipping method, customer profile and per-turn spending in the config panel
    When the client posts a message to POST /chat
    Then the turn receives an invocation state with the token subject as user_id and the settings values re-read for this turn
    And the agent runs with the BudgetGuard hook bound to this turn's ledger record

  @ACC-066
  Scenario: One account cannot read or reuse another account's session or settings
    Given a session and config panel settings belonging to a different account
    When an authenticated client posts to POST /chat naming that other session
    Then the response is HTTP 403 and no data of the other account is revealed
    And no agent turn runs under the other account's settings
    And the other account's session and settings are unchanged
