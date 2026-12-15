// Chat panel (Plan 30 §2.1, Plan 55 slice B, Plan 54 P1-1/P1-2 slice C):
// bubble transcript (user right / assistant left), thinking status
// row, suggestion chips, autosizing textarea composer (Enter submits,
// Shift+Enter newline), MessageScroller-owned scrolling, and the
// in-memory session list. Conversation state lives in App; this panel
// sends through callbacks. User text stays plain text; only assistant
// text (inside TurnOutcomeView) goes through the safe markdown renderer.

import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import type { ChatResponse, SessionDetailView, TurnStatus } from "../types";
import { TURN_STATUSES } from "../types";
import TurnOutcomeView from "./TurnOutcomeView";
import { Bubble, BubbleContent } from "./ui/bubble";
import { Button } from "./ui/button";
import { Message, MessageContent, MessageFooter } from "./ui/message";
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "./ui/message-scroller";
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupTextarea,
} from "./ui/input-group";

import { AuthoredIconShell, CopyIcon, StarIcon } from "./AuthoredIcons";

// Arrow-down icon (shared authored shell in AuthoredIcons.tsx; the
// icon package stays confined to ui/**). Both arrow icons share the
// shell; only the path data differs.
function ScrollDownIcon() {
  return <AuthoredIconShell paths={["M12 5v14", "m19 12-7 7-7-7"]} />;
}

// Arrow-up (send) icon.
function SendIcon() {
  return <AuthoredIconShell paths={["M12 19V5", "m5 12 7-7 7 7"]} />;
}

export interface LocalTurn {
  id: string;
  userMessage: string;
  response: ChatResponse | null;
  /** True when the send failed with a retryable 500/network error (§2.4). */
  failed: boolean;
  /** Epoch milliseconds when the turn was created; optional for older turns. */
  createdAt?: number;
  /** Async task id once POST /chat/tasks returns 202 (Plan 63 §20 pin 5). */
  taskId?: string;
  /** Server session id once the async task is created. */
  sessionId?: string;
  /** Poll-terminal error copy; absent renders the default error copy. */
  failureMessage?: string;
}

export interface LocalConversation {
  id: string;
  label: string;
  sessionId: string | null;
  status: "open" | "closed";
  turns: LocalTurn[];
  /**
   * Server-stub hydration flag (Plan 69 §D-E): false means the detail
   * transcript has not been loaded yet; absent/true means hydrated
   * (locally created conversations never need a detail fetch).
   */
  hydrated?: boolean;
  /** Star/favorite flag (Plan 80 §B.7.8); absent reads as off. */
  starred?: boolean;
}

export function newId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `id-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function createConversation(): LocalConversation {
  return {
    id: newId(),
    label: "Sem mensagens ainda",
    sessionId: null,
    status: "open",
    turns: [],
  };
}

/**
 * Project a stored session detail into local turns (Plan 69 §D-E).
 * Sequential user->assistant pairing: an assistant entry closes the
 * latest unpaired user entry (consecutive users collapse to the latest
 * pending one); orphan assistant entries with no pending user are
 * skipped; a trailing unpaired user becomes a response-null turn.
 * Pre-enrichment entries restore with defaults (empty task_id/commits/
 * blocked, "completed" status for unknown ones). No createdAt exists
 * in stored history, so restored turns omit the timestamp.
 */
export function projectHistory(detail: SessionDetailView): LocalTurn[] {
  const turns: LocalTurn[] = [];
  let pendingUser: string | null = null;
  for (const entry of detail.history ?? []) {
    if (entry.role === "user") {
      pendingUser = entry.content ?? "";
      continue;
    }
    if (entry.role !== "assistant" || pendingUser === null) {
      continue;
    }
    const status: TurnStatus =
      typeof entry.status === "string" && TURN_STATUSES.has(entry.status)
        ? (entry.status as TurnStatus)
        : "completed";
    turns.push({
      id: newId(),
      userMessage: pendingUser,
      failed: false,
      response: {
        task_id: entry.task_id ?? "",
        session_id: detail.session_id,
        status,
        outcome: {
          text: entry.content ?? null,
          clarification: entry.clarification ?? null,
          commits: entry.commits ?? [],
          blocked: entry.blocked ?? [],
        },
      },
    });
    pendingUser = null;
  }
  if (pendingUser !== null) {
    turns.push({
      id: newId(),
      userMessage: pendingUser,
      response: null,
      failed: false,
    });
  }
  return turns;
}

interface ChatPanelProps {
  conversations: LocalConversation[];
  activeConversation: LocalConversation;
  sending: boolean;
  onSelectConversation: (id: string) => void;
  onNewConversation: () => void;
  onSend: (message: string) => void;
  onRetry: (turnId: string) => void;
  onToggleStar?: (id: string) => void;
  /**
   * Optional thinking-row text (Plan 78 S3.5 S5c seam, unwired in P2:
   * App does not pass it). When present and sending, it renders as the
   * visible status text instead of the sr-only default.
   */
  thinkingStatusText?: string;
}

// Starter prompts for the empty state (pt-BR user-facing copy). Clicking
// a chip goes through the exact same onSend path as typed text, so the
// App-side sending guard still applies.
const SUGGESTION_PROMPTS: string[] = [
  "Olá! Como você pode me ajudar?",
  "Quero comprar um produto. Por onde eu começo?",
  "O que você consegue fazer?",
];

const COMPOSER_MAX_HEIGHT_PX = 160;

function formatTimestamp(createdAt: number): { iso: string; label: string } | null {
  const date = new Date(createdAt);
  if (!Number.isFinite(date.getTime())) {
    return null;
  }
  return {
    iso: date.toISOString(),
    label: date.toLocaleTimeString("pt-BR", {
      hour: "2-digit",
      minute: "2-digit",
    }),
  };
}

// One transcript turn inside its scroller Item: the user's muted
// end-aligned bubble plus, when present, the assistant outcome (bare
// in MessageContent, no Bubble chrome) or the destructive error
// bubble with its footer retry.
function TurnBubble({
  turn,
  sending,
  onRetry,
}: {
  turn: LocalTurn;
  sending: boolean;
  onRetry: (turnId: string) => void;
}) {
  const timestamp =
    turn.createdAt !== undefined ? formatTimestamp(turn.createdAt) : null;
  const showErrorBubble = turn.failed && turn.response === null;
  return (
    <div className="turn">
      <Message align="end" aria-label="Você">
        <span className="avatar" aria-hidden="true">
          V
        </span>
        <MessageContent>
          <Bubble align="end" variant="muted">
            <BubbleContent>
              <div className="bubble-meta">
                <span className="bubble-author">Você</span>
                {timestamp !== null ? (
                  <time dateTime={timestamp.iso}>{timestamp.label}</time>
                ) : null}
              </div>
              {/* Plain React text children: user input is
                  never parsed as markdown or HTML. */}
              <p className="bubble-text">{turn.userMessage}</p>
            </BubbleContent>
          </Bubble>
        </MessageContent>
      </Message>

      {turn.response !== null ? (
        <Message aria-label="Agente">
          <span className="avatar" aria-hidden="true">
            A
          </span>
          <MessageContent>
            <div className="bubble-meta">
              <span className="bubble-author">Agente</span>
            </div>
            <TurnOutcomeView response={turn.response} />
          </MessageContent>
        </Message>
      ) : null}

      {showErrorBubble ? (
        <Message aria-label="Agente">
          <span className="avatar" aria-hidden="true">
            A
          </span>
          <MessageContent>
            <Bubble variant="destructive">
              <BubbleContent>
                <p className="error-text">
                  {turn.failureMessage ??
                    "Não foi possível enviar sua mensagem. Tente novamente."}
                </p>
              </BubbleContent>
              <MessageFooter>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={() => onRetry(turn.id)}
                  disabled={sending}
                >
                  Tentar novamente
                </Button>
              </MessageFooter>
            </Bubble>
          </MessageContent>
        </Message>
      ) : null}
    </div>
  );
}

export default function ChatPanel(props: ChatPanelProps) {
  const { conversations, activeConversation, sending } = props;
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, [activeConversation.id]);

  useEffect(() => {
    if (!sending) {
      inputRef.current?.focus();
    }
  }, [sending]);

  // Textarea autosize: grow with content up to the cap, shrink back on
  // clear/send (draft resets to "" in submitDraft). Height is written
  // imperatively so no style prop fights the layout.
  useEffect(() => {
    const element = inputRef.current;
    if (!element) {
      return;
    }
    element.style.height = "auto";
    const nextHeight = Math.min(element.scrollHeight, COMPOSER_MAX_HEIGHT_PX);
    element.style.height = `${nextHeight}px`;
  }, [draft]);

  const submitDraft = () => {
    const message = draft.trim();
    if (!message || sending) {
      return;
    }
    props.onSend(message);
    setDraft("");
    inputRef.current?.focus();
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    submitDraft();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submitDraft();
    }
  };

  const handleSuggestionClick = (prompt: string) => {
    if (sending) {
      return;
    }
    props.onSend(prompt);
    inputRef.current?.focus();
  };

  const copyFullIdSilently = () => {
    const sessionId = activeConversation.sessionId;
    if (!sessionId) {
      return;
    }
    try {
      void navigator.clipboard?.writeText(sessionId).catch(() => undefined);
    } catch {
      // Silent: clipboard denial must never surface or crash.
    }
  };

  const isEmpty = activeConversation.turns.length === 0;

  return (
    <section aria-label="Conversa" className="chat-panel">
      <div className="chat-layout">
        <nav aria-label="Conversas" className="conversation-nav">
          <Button
            type="button"
            className="btn-primary conversation-new-button"
            onClick={props.onNewConversation}
          >
            Nova conversa
          </Button>
          <ul className="conversation-list">
            {conversations.map((conversation) => (
              <li key={conversation.id} className="conversation-row">
                <button
                  type="button"
                  className="conversation-item"
                  aria-label={
                    "Abrir conversa: " +
                    conversation.label +
                    (conversation.status === "closed" ? " (encerrada)" : "")
                  }
                  onClick={() => props.onSelectConversation(conversation.id)}
                  aria-current={
                    conversation.id === activeConversation.id ? "true" : undefined
                  }
                >
                  {conversation.label}
                  {conversation.status === "closed" ? " (encerrada)" : ""}
                </button>
                <button
                  type="button"
                  className="conversation-star"
                  disabled={conversation.sessionId === null}
                  aria-pressed={conversation.starred ?? false}
                  aria-label={
                    conversation.starred
                      ? "Desfavoritar conversa"
                      : "Favoritar conversa"
                  }
                  title={
                    conversation.starred
                      ? "Desfavoritar conversa"
                      : "Favoritar conversa"
                  }
                  onClick={(event) => {
                    event.preventDefault();
                    event.stopPropagation();
                    props.onToggleStar?.(conversation.id);
                  }}
                >
                  <StarIcon filled={conversation.starred ?? false} />
                </button>
              </li>
            ))}
          </ul>
          <p className="conversation-note">Suas conversas são salvas na sua conta e voltam quando você entrar novamente.</p>
          {activeConversation.sessionId ? (
            <p className="conversation-session">
              <span>ID da conversa</span>{" "}
              <span
                className="conversation-session-id"
                title={activeConversation.sessionId}
              >
                {activeConversation.sessionId.slice(0, 8)}
              </span>{" "}
              <button
                type="button"
                className="conversation-session-copy"
                title={activeConversation.sessionId}
                aria-label="Copiar ID da conversa"
                onClick={copyFullIdSilently}
              >
                <CopyIcon />
              </button>
            </p>
          ) : null}
        </nav>

        <div className="chat-main">
          <div className="transcript">
            <MessageScrollerProvider
              key={activeConversation.id}
              autoScroll
              defaultScrollPosition="last-anchor"
            >
              <MessageScroller aria-live="polite">
                <MessageScrollerViewport aria-label="Mensagens">
                  <MessageScrollerContent
                    role="log"
                    aria-live="polite"
                    aria-relevant="additions"
                    aria-busy={sending}
                  >
                    {isEmpty ? (
                      <MessageScrollerItem>
                        <div className="welcome-bubble">
                          <p>Olá! Envie uma mensagem para começar.</p>
                          <ul className="suggestion-chips">
                            {SUGGESTION_PROMPTS.map((prompt) => (
                              <li key={prompt}>
                                <button
                                  type="button"
                                  className="suggestion-chip"
                                  onClick={() => handleSuggestionClick(prompt)}
                                  disabled={sending}
                                >
                                  {prompt}
                                </button>
                              </li>
                            ))}
                          </ul>
                        </div>
                      </MessageScrollerItem>
                    ) : (
                      activeConversation.turns.map((turn) => (
                        <MessageScrollerItem
                          key={turn.id}
                          messageId={turn.id}
                          scrollAnchor
                        >
                          <TurnBubble
                            turn={turn}
                            sending={sending}
                            onRetry={props.onRetry}
                          />
                        </MessageScrollerItem>
                      ))
                    )}

                    {sending ? (
                      <MessageScrollerItem>
                        <div
                          className="thinking-status"
                          role="status"
                          aria-label="Pensando…"
                        >
                          {props.thinkingStatusText ? (
                            <span>{props.thinkingStatusText}</span>
                          ) : (
                            <span className="sr-only">Pensando…</span>
                          )}
                          <span className="thinking-dots" aria-hidden="true">
                            <span />
                            <span />
                            <span />
                          </span>
                        </div>
                      </MessageScrollerItem>
                    ) : null}
                  </MessageScrollerContent>
                </MessageScrollerViewport>
                <MessageScrollerButton direction="end">
                  <ScrollDownIcon />
                  <span className="sr-only">Ir para o fim</span>
                </MessageScrollerButton>
              </MessageScroller>
            </MessageScrollerProvider>
          </div>

          <form className="composer" onSubmit={handleSubmit}>
            <label htmlFor="chat-message" className="composer-label">
              Mensagem
            </label>{" "}
            <InputGroup className="composer-group focus-within:border-ring has-[[data-slot=input-group-control]:focus-visible]:ring-0">
              <InputGroupTextarea
                id="chat-message"
                className="field-sizing-fixed composer-input outline-none focus-visible:outline-none focus-visible:ring-0"
                ref={inputRef}
                rows={3}
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={handleKeyDown}
              />
              <InputGroupAddon align="block-end" className="justify-end">
                <InputGroupButton
                  type="submit"
                  variant="default"
                  size="sm"
                  aria-label="Enviar"
                  className="size-8 p-0 rounded-full disabled:bg-muted disabled:text-muted-foreground"
                  disabled={sending || draft.trim() === ""}
                >
                  <SendIcon />
                </InputGroupButton>
              </InputGroupAddon>
            </InputGroup>
          </form>
        </div>
      </div>
    </section>
  );
}
