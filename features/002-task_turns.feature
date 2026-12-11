# Acceptance scenarios: task = one chat turn; many tasks per session.
# Added by user clarification, 2026-12-10: instead of one task per session,
# a session contains multiple tasks in sequence. A task begins when the
# shopper sends a request and ends when the agent returns its response —
# including a clarification request. There are no multi-turn tasks.
# Each task gets its own task_id, its own ledger record and the account's
# configured per-turn spending as its cap (features/004-spend_cap.feature).

Feature: One task per chat turn, many tasks per session
  As a shopper
  I want each message to start a fresh budgeted turn in my session
  So that spending, clarification and commits never leak across turns

  @ACC-058
  Scenario: Sequential tasks in one session each get a fresh per-turn cap
    Given the config panel per-turn spending for the account is 0.05 USDC
    And a first task in a session spent 0.05 USDC and returned its response
    When the shopper sends a new message in the same session
    Then a new task starts with a new task_id
    And its ledger cap is the full configured 0.05 USDC again
    And spend and reservations from the finished task do not reduce the new task

  @ACC-059
  Scenario: Reservations held by a clarification-ending turn are released at turn end
    Given a turn that ends with a clarification response under ACC-007
    And that turn still holds an unsettled reservation of 0.01 USDC
    When the turn ends
    Then the reservation is released and the turn remaining balance is restored
    When the shopper replies and a new turn starts in the same session
    Then a fresh per-turn cap applies to the new turn

  @ACC-060
  Scenario: Changing per-turn spending in the config panel applies from the next task
    Given a running task with a ledger cap of 0.05 USDC from the config panel
    When the account per-turn spending is changed to 0.03 USDC while the task runs
    Then the running task keeps the 0.05 USDC cap
    And the next task in the session starts with a 0.03 USDC cap
    And a paid call that would exceed 0.03 USDC is blocked in that next task

  @ACC-061
  Scenario: Config panel settings persist per account across sessions
    Given an account whose config panel sets postal code 01310-000 and per-turn spending 0.03 USDC
    When the shopper starts a new session and sends a first message
    Then the first task reads that postal code from the account settings
    And the first task ledger cap is 0.03 USDC
    And settings of a different account never apply to this session
