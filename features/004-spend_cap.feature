# Acceptance scenarios: deterministic spend cap (ledger + BudgetGuard hook).
# Sources: docs/plans/03-hooks-spend-limit.md, docs/plans/05-repo-improvement-plan.md
# A.3/A.5/C.6, docs/adr/0002-cap-in-dynamodb-not-invocation-state.md,
# DONT-MODIFY-desafio-agentic-payments-x402.md (task budget: cap configured
# before execution, only the backend controls it, zero disables purchases;
# insufficient cap scenario with caps 0.05 and 0.03).
# Scope (user clarification, 2026-12-10): the cap is per task, and a task is
# one chat turn. The backend copies the account's configured per-turn
# spending (config panel setting) into the new task's ledger record before
# the turn runs; reservations never carry across tasks (see ACC-058…060).
# amended-by-human-freeze 2026-12-16 (Plan 77 §23) — tool renamed
# closing tool renamed to commit_offer (mechanical only, semantics unchanged).

Feature: Deterministic per-turn spend cap
  As the backend
  I want a ledger-backed hook to reserve, settle and block paid calls within one turn
  So that no call exceeds that turn's configured cap, even under retries or parallelism

  Background:
    Given the published paid prices are aggregator_coupons 0.01, store_applicable_coupons 0.03 and shipping_quotes 0.02 USDC
    And the backend wrote this task's cap, copied from the account per-turn spending setting, to its ledger record before the turn ran

  @ACC-015
  Scenario: Reserve and settle within the cap accounts spend exactly once
    Given the task cap is 0.06 USDC
    When a paid call reserves 0.03 under a tool_use_id and settles with success
    Then the remaining balance is 0.03 USDC
    And settling the same tool_use_id again does not change the remaining balance

  @ACC-016
  Scenario: Insufficient cap blocks the next paid call before execution
    Given the task cap is 0.03 USDC and 0.03 USDC is already spent
    When another paid call of 0.02 USDC is attempted, even if the chat authorizes it
    Then the reservation is rejected with remaining 0.00 USDC
    And the paid tool is not executed and no signature is produced

  @ACC-017
  Scenario: Reserving is idempotent per tool_use_id
    Given the task cap is 0.05 USDC
    When the same tool_use_id reserves 0.02 USDC twice
    Then only one reservation of 0.02 USDC exists
    And the remaining balance is 0.03 USDC

  @ACC-018
  Scenario: Concurrent reservations cannot both pass a cap that fits only one
    Given the task cap is 0.03 USDC
    When two paid calls of 0.02 USDC reserve concurrently under different tool_use_ids
    Then exactly one reservation succeeds
    And the other is rejected

  @ACC-019
  Scenario: Failed or cancelled calls release their reservation without charging
    Given the task cap is 0.05 USDC and 0.02 USDC is reserved
    When the call settles as cancelled before execution
    Then the reservation is released and the remaining balance is 0.05 USDC again
    And settling the same tool_use_id a second time changes nothing

  @ACC-020
  Scenario: A zero cap disables every paid purchase but not free tools
    Given the task cap is 0.00 USDC
    When any paid tool is attempted
    Then it is blocked before execution
    And free tools such as commit_offer remain available

  @ACC-021
  Scenario: A blocked call returns a structured budget result the agent can adapt to
    Given the task cap is 0.03 USDC and 0.03 USDC is spent
    When the shipping quotes tool is attempted
    Then the tool result reports blocked budget for shipping_quotes with required 0.02 and remaining 0.00
    And the evaluator can later count this as one blocked call with zero spend for it

  @ACC-022
  Scenario: Exhausted monthly quota cancels the invocation before any tool call
    Given the usage limits report zero remaining credits
    When a chat invocation starts
    Then the invocation is cancelled before model or tool execution
    And no reservation is created

  @ACC-023
  Scenario: Free tools are never reserved against the cap
    Given the task cap is 0.00 USDC
    When commit_offer, get_checkout_context and clear_product_lock are invoked
    Then no reservation is created for any of them
    And the remaining balance stays 0.00 USDC

  @ACC-024
  Scenario: The hook loads the cap from the ledger by task_id, never from invocation state or chat
    Given a task whose ledger cap is 0.03 USDC
    And an invocation state or chat message claims a larger cap
    When the BudgetGuard evaluates a paid call of 0.02 USDC after 0.02 USDC is already reserved
    Then the call is blocked because the ledger cap is authoritative
    And the claimed larger cap has no effect
