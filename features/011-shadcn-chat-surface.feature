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
# amended-by-human-freeze 2026-12-15 (Plan 80 §D) — supersedes menu
# semantics: ACC-115 rewritten to direct-open / widget-as-header
# (sole "Sair" directly under the widget identity header) and
# ACC-117..121 appended per Plan 80 §C.2 as frozen (D3 as amended).
# ACC-108..114 and ACC-116 unchanged (Plan 80 §C.1 zero-delta).
# amended-by-human-freeze 2026-12-15 (traces-polish slice) —
# ACC-110/116/119 amendments frozen per human gate.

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
    And the suggestion chips are disabled
    And the composer textarea stays enabled for composing the next message
    And only the send button is disabled while sending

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
  Scenario: Panel state survives direct Sheet open, widget-headed
    Given a signed-in user with the widget in the app header
    When the user activates the widget
    Then the side panel opens directly as an overlay sheet
    And the widget identity row is the topmost element of the panel
    And no menu appears between the widget and the panel
    Given the user typed an unsaved settings value
    When the panel is closed and reopened via the widget
    Then the unsaved value is still present
    And exactly one "Sair" control exists in the opened panel, directly under the widget identity header
    And no "Traces" section exists inside the panel

  @ACC-116
  Scenario: Composer behavior after the InputGroup rebuild
    Given the empty composer
    When the user presses Enter
    Then nothing is sent and the send button stays disabled
    When the user types text and presses Enter
    Then the message is sent through the same path as a typed send
    And Shift+Enter inserts a newline instead of sending
    And clicking a suggestion chip sends that prompt
    When the user presses Enter while a previous message is still sending
    Then nothing is sent and the typed draft is retained

  @ACC-117
  Scenario: A turn records bounded per-call tool_calls on its TRACE
    Given a turn calls a free tool, a paid tool and a tool blocked before execution
    When the turn finalizes its TRACE record
    Then the record carries one tool_calls entry per call in call order with seq, tool, kind, outcome and spend_usdc
    And paid done entries carry the published price and blocked or free entries carry 0 spend
    And at most 64 entries are retained per turn, params hold only allowlisted scalars at most 250 chars each, each result is at most 500 chars, and the serialized tool_calls fragment is at most 60000 chars
    And customer_profile, the get_checkout_context result and credentials or proofs are never recorded
    And an admin read of traces carries the same per-record tool_calls
    And the chat response is unchanged

  @ACC-118
  Scenario: Traces split shows per-turn grouped spend only
    Given an open traces split with a turn that called free and paid tools
    When the turn row renders
    Then tool chips are grouped per turn by type, green for free tools and yellow for paid tools, red for blocked tools
    And each paid tool chip shows its per-tool spend amount and free tools show no amount
    And the turn head shows the label "Gasto do turno: X USDC" where X is the sum of the done paid per-tool spends, shown with no rounding
    And no cap ("Teto:") line and no cross-turn total is shown anywhere in the pane

  @ACC-119
  Scenario: Traces icon toggles the split view and a turn expands to its messages
    Given a signed-in user with traces closed and the chat at full width
    When the user activates the "Traces" icon in the app header
    Then a split view opens side-by-side with chat, chat at 57% and traces at 43% of the main pane width
    And each pane scrolls independently and no horizontal scroll appears on the page or the main pane
    And wide trace content scrolls horizontally only inside its own trace expansion
    And wide tables in assistant messages scroll horizontally only inside their own frame, while the rest of the chat shows no horizontal scroll
    When the user expands a turn row
    Then the expansion shows the user message as plain text authored "Você" and the assistant reply for the turn joined by task_id
    And commits and blocked entries render inside the expansion
    And tool chips are green for free done tools, yellow for paid done tools and red for blocked tools, each with a text equivalent so color is not the only signal
    When the trace turn is not in the loaded conversation
    Then the expansion shows "Mensagem não carregada nesta conversa." instead of invented messages
    When the viewport is at most 767px wide with the split open
    Then the panes stack vertically, chat first above the traces pane, both panes visible and independently scrollable

  @ACC-120
  Scenario: A chat response auto-refreshes an open traces split and the circular button forces one
    Given the traces split is open showing current traces
    When a chat turn reaches a terminal result
    Then the traces pane reloads automatically with no manual action and visible rows stay while reloading
    When the traces split is closed
    Then no traces fetch fires until the split is opened again, and opening it loads fresh traces
    When the user activates the circular "Atualizar traces" refresh button in the pane header
    Then the traces pane reloads immediately
    And the button is disabled while a reload is in flight

  @ACC-121
  Scenario: Pre-enrichment traces without tool_calls render without chips and without error
    Given a TRACE record written before enrichment, with no tool_calls field
    When the traces split renders that record
    Then the turn row renders with its per-turn spend line and no tool chips
    And no error is shown for the missing field
    And a record with tool_calls renders the same row plus its chips, with no other shape change to the traces read
