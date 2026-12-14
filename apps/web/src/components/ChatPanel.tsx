// Chat panel (Plan 30 §2.1, Plan 55 slice B, Plan 54 P1-1/P1-2 slice C):
// bubble transcript (user right / assistant left), thinking bubble,
// suggestion chips, autosizing textarea composer (Enter submits,
// Shift+Enter newline), follow-bottom scrolling, and the in-memory
// session list. Conversation state lives in App; this panel sends
// through callbacks. User text stays plain text; only assistant text
// (inside TurnOutcomeView) goes through the safe markdown renderer.

import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent, ReactNode } from "react";
import type { ChatResponse, SessionDetailView, TurnStatus } from "../types";
import { TURN_STATUSES } from "../types";
import TurnOutcomeView from "./TurnOutcomeView";
import { Button } from "./ui/button";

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
const FOLLOW_BOTTOM_SLACK_PX = 48;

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

// Shared shell for every assistant-side bubble (outcome, error, thinking):
// assistant row + "A" avatar + bubble div + "Agente" author meta. Only the
// bubble class/role and the body differ per call site.
function AssistantBubble({
  children,
  bubbleClassName = "bubble bubble-assistant",
  showAuthor = true,
  role,
  ariaLabel,
}: {
  children: ReactNode;
  bubbleClassName?: string;
  showAuthor?: boolean;
  role?: "status";
  ariaLabel?: string;
}) {
  return (
    <article className="bubble-row bubble-row-assistant" aria-label="Agente">
      <span className="avatar" aria-hidden="true">
        A
      </span>
      <div className={bubbleClassName} role={role} aria-label={ariaLabel}>
        {showAuthor ? (
          <div className="bubble-meta">
            <span className="bubble-author">Agente</span>
          </div>
        ) : null}
        {children}
      </div>
    </article>
  );
}

// One transcript turn: the user's bubble plus, when present, the
// assistant outcome bubble or the retryable-error bubble.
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
    <li className="turn">
      <article className="bubble-row bubble-row-user" aria-label="Você">
        <span className="avatar" aria-hidden="true">
          V
        </span>
        <div className="bubble bubble-user">
          <div className="bubble-meta">
            <span className="bubble-author">Você</span>
            {timestamp !== null ? (
              <time dateTime={timestamp.iso}>{timestamp.label}</time>
            ) : null}
          </div>
          {/* Plain React text children: user input is
              never parsed as markdown or HTML. */}
          <p className="bubble-text">{turn.userMessage}</p>
        </div>
      </article>

      {turn.response !== null ? (
        <AssistantBubble>
          <TurnOutcomeView response={turn.response} />
        </AssistantBubble>
      ) : null}

      {showErrorBubble ? (
        <AssistantBubble bubbleClassName="bubble bubble-assistant bubble-error">
          <p className="error-text">
            {turn.failureMessage ??
              "Não foi possível enviar sua mensagem. Tente novamente."}
          </p>
          <button
            type="button"
            className="retry-button"
            onClick={() => onRetry(turn.id)}
            disabled={sending}
          >
            Tentar novamente
          </button>
        </AssistantBubble>
      ) : null}
    </li>
  );
}

export default function ChatPanel(props: ChatPanelProps) {
  const { conversations, activeConversation, sending } = props;
  const [draft, setDraft] = useState("");
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const transcriptRef = useRef<HTMLDivElement>(null);
  const pinnedToBottomRef = useRef(true);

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

  // Follow-bottom tracking: scrolling up yields (pinned = false);
  // returning near the bottom re-pins. Switching conversations restarts
  // pinned so the new transcript opens at its latest turn.
  useEffect(() => {
    pinnedToBottomRef.current = true;
  }, [activeConversation.id]);

  useEffect(() => {
    if (!pinnedToBottomRef.current) {
      return;
    }
    const element = transcriptRef.current;
    if (!element) {
      return;
    }
    element.scrollTop = element.scrollHeight;
  }, [activeConversation.turns, sending, activeConversation.id]);

  const handleTranscriptScroll = () => {
    const element = transcriptRef.current;
    if (!element) {
      return;
    }
    const distanceFromBottom =
      element.scrollHeight - element.scrollTop - element.clientHeight;
    pinnedToBottomRef.current = distanceFromBottom <= FOLLOW_BOTTOM_SLACK_PX;
  };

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
              <li key={conversation.id}>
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
              </li>
            ))}
          </ul>
          <p className="conversation-note">Suas conversas são salvas na sua conta e voltam quando você entrar novamente.</p>
        </nav>

        <div className="chat-main">
          <div
            ref={transcriptRef}
            className="transcript"
            aria-live="polite"
            onScroll={handleTranscriptScroll}
          >
            {isEmpty ? (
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
            ) : (
              <ol className="bubble-list">
                {activeConversation.turns.map((turn) => (
                  <TurnBubble
                    key={turn.id}
                    turn={turn}
                    sending={sending}
                    onRetry={props.onRetry}
                  />
                ))}
              </ol>
            )}

            {sending ? (
              <AssistantBubble
                bubbleClassName="bubble bubble-assistant bubble-thinking"
                showAuthor={false}
                role="status"
                ariaLabel="Pensando…"
              >
                <span className="sr-only">Pensando…</span>
                <span className="thinking-dots" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </span>
              </AssistantBubble>
            ) : null}
          </div>

          <form className="composer" onSubmit={handleSubmit}>
            <label htmlFor="chat-message" className="composer-label">
              Mensagem
            </label>{" "}
            <textarea
              id="chat-message"
              className="composer-input"
              ref={inputRef}
              rows={3}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={handleKeyDown}
              disabled={sending}
            />{" "}
            <button
              type="submit"
              className="send-button"
              disabled={sending || draft.trim() === ""}
            >
              Enviar
            </button>
          </form>
        </div>
      </div>
    </section>
  );
}
