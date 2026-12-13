// Chat panel (Plan 30 §2.1, Plan 55 slice B polish): transcript,
// textarea composer (Enter submits, Shift+Enter newline), in-memory
// session list. Conversation state lives in App; this panel sends
// through callbacks. Model/user text stays plain-text-safe.

import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import type { ChatResponse } from "../types";
import TurnOutcomeView from "./TurnOutcomeView";

export interface LocalTurn {
  id: string;
  userMessage: string;
  response: ChatResponse | null;
  /** True when the send failed with a retryable 500/network error (§2.4). */
  failed: boolean;
}

export interface LocalConversation {
  id: string;
  label: string;
  sessionId: string | null;
  status: "open" | "closed";
  turns: LocalTurn[];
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
    label: "Nova conversa",
    sessionId: null,
    status: "open",
    turns: [],
  };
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

  return (
    <section aria-label="Conversa" style={{ flex: "2 1 420px", minWidth: 300 }}>
      <div style={{ display: "flex", gap: 16, alignItems: "flex-start" }}>
        <nav aria-label="Conversas" style={{ minWidth: 160 }}>
          <button type="button" onClick={props.onNewConversation}>
            Nova conversa
          </button>
          <ul style={{ listStyle: "none", padding: 0 }}>
            {conversations.map((conversation) => (
              <li key={conversation.id}>
                <button
                  type="button"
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
          <p>As conversas ficam apenas nesta página e somem ao recarregar.</p>
        </nav>

        <div style={{ flex: 1 }}>
          <div aria-live="polite">
            {activeConversation.turns.length === 0 ? (
              <p>Envie uma mensagem para começar.</p>
            ) : null}
            {activeConversation.turns.map((turn) => (
              <div
                key={turn.id}
                style={{ border: "1px solid #ddd", padding: 10, marginBottom: 10 }}
              >
                <p>
                  <strong>Você:</strong> {turn.userMessage}
                </p>
                {turn.response !== null ? (
                  <TurnOutcomeView response={turn.response} />
                ) : null}
                {turn.failed && turn.response === null ? (
                  <button
                    type="button"
                    onClick={() => props.onRetry(turn.id)}
                    disabled={sending}
                  >
                    Tentar novamente
                  </button>
                ) : null}
              </div>
            ))}
          </div>

          {sending ? <p aria-live="polite">Pensando…</p> : null}

          <form onSubmit={handleSubmit}>
            <label htmlFor="chat-message">Mensagem</label>{" "}
            <textarea
              id="chat-message"
              ref={inputRef}
              rows={3}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={handleKeyDown}
              disabled={sending}
            />{" "}
            <button
              type="submit"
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
