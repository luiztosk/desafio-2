# Acceptance scenarios: shadcn chat surface (Plan 72 P2).
# Frozen 2026-12-14 by human (freeze gate: Plan 78 §12 + §11.2 F1/F2
# second confirmations). P2 coder slices bound in implementation phase.
# Immutable after this commit; any later change requires a new human
# freeze gate. Sources: docs/plans/78-shadcn-p2-chat-spec.md section 8
# (ACC-108..116 exactly as amended: 108/109/112/113/114 rewritten
# native, 110/111 wording, 115 contingent->FROZEN on F1, 116 as written).
# Covers ACC-108..116 only; ACC-091..107 remain PROPOSED under
# Plans 63/62/68/69. Upstream patterns fetched 2026-12-14 (AI Elements
# Message + Message Scroller examples, Plan 78 §1/§12).

Feature: shadcn chat surface (Plan 72 P2)

  @ACC-108
  Scenario: User text is plain, in a muted end-aligned bubble
    Given a signed-in user sends the literal text "<b>Olá</b> **negrito**"
    When the user bubble renders
    Then the bubble shows that literal text authored "Você"
    And no bold or HTML element is created from the user text
    And the bubble carries the muted variant surface

  @ACC-109
  Scenario: Assistant outcome renders verbatim as bare content
    Given the agent replied with text, a commit, a blocked entry and a clarification
    When the assistant message renders
    Then the markdown is rendered safely with external links rel="noopener noreferrer"
    And the commit chip shows store, product and coupon verbatim ("sem cupom" when absent)
    And blocked entries and the clarification callout are shown verbatim and distinctly

  @ACC-110
  Scenario: Thinking state spans the async task
    Given the user sends a message
    And the created task is still queued or running
    Then a "Pensando…" status region is visible
    And the composer and the suggestion chips are disabled

  @ACC-111
  Scenario: Completion replaces thinking with the outcome
    Given a thinking indicator is visible for a pending turn
    When the task completes
    Then the thinking indicator is gone
    And the assistant outcome with its commit chips is visible

  @ACC-112
  Scenario: Terminal failure shows the destructive error bubble and retry re-sends
    Given a pending turn whose task failed terminally
    When the error bubble renders
    Then it shows "Algo deu errado ao concluir sua mensagem. Tente novamente."
    And a "Tentar novamente" button is available
    When the user activates retry
    Then the same user bubble returns to the thinking state
    And no second user bubble is appended

  @ACC-113
  Scenario: Upstream reader place (anchoring, last-anchor, live edge)
    Given a saved conversation with more turns than fit the transcript viewport
    When the user opens the conversation
    Then the last user turn is shown near the top with the previous turn peeking above
    When the user sends a new message
    Then the new turn anchors near the top and the pending reply is visible below it
    When the reply completes while the reader is at the live edge
    Then the latest content is followed into view
    When the user scrolls up and another reply completes
    Then the viewport stays where the user left it
    And a jump-to-end control is active
    When the user activates the jump-to-end control
    Then the latest content is shown and following resumes

  @ACC-114
  Scenario: Transcript announcements (log region)
    Given transcript content is a log with additions-only announcements
    When an assistant turn completes while sending was in flight
    Then the completed content is announced without moving focus
    And while sending, the region is busy-marked
    And the thinking indicator keeps role="status"

  @ACC-115
  Scenario: Panel state survives Sheet close
    Given the user typed an unsaved settings value
    When the panel is closed and reopened
    Then the unsaved value is still present
    And exactly one "Sair" control exists in the opened surface
    And the panel presents as an overlay sheet, not an inline region

  @ACC-116
  Scenario: Composer behavior after the InputGroup rebuild
    Given the empty composer
    When the user presses Enter
    Then nothing is sent and the send button stays disabled
    When the user types text and presses Enter
    Then the message is sent through the same path as a typed send
    And Shift+Enter inserts a newline instead of sending
    And clicking a suggestion chip sends that prompt
