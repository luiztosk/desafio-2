// Composition root (Plan 30 §2): token state (memory only, §3 G5) plus
// in-memory conversation state (G2). Sends go through apiClient only.

import { useState } from "react";
import ChatPanel from "./components/ChatPanel";
import type { LocalConversation } from "./components/ChatPanel";
import { createConversation, newId } from "./components/ChatPanel";
import SettingsPanel from "./components/SettingsPanel";
import { ApiError, sendChatMessage } from "./apiClient";
import type { ChatRequest } from "./types";

interface UiError {
  message: string;
  offerNewConversation: boolean;
}

// §2.4 fixed pt-BR copy per error class; never raw server JSON, never inferred
// cross-account data (ACC-066 UI leg).
function toUiError(error: ApiError): UiError {
  switch (error.status) {
    case 401:
      return {
        message:
          "Não foi possível autenticar. Verifique o token e tente novamente.",
        offerNewConversation: false,
      };
    case 403:
      return {
        message: "Esta conversa não está acessível.",
        offerNewConversation: true,
      };
    case 404:
      return {
        message: "Conversa não encontrada.",
        offerNewConversation: true,
      };
    case 422: {
      const fields = error.fields ?? [];
      return {
        message:
          fields.length > 0
            ? `Dados inválidos: ${fields.join(", ")}.`
            : "Dados inválidos.",
        offerNewConversation: false,
      };
    }
    default:
      return {
        message: "Algo deu errado. Tente novamente.",
        offerNewConversation: false,
      };
  }
}

function truncateLabel(text: string): string {
  const trimmed = text.trim();
  return trimmed.length > 40 ? `${trimmed.slice(0, 40)}…` : trimmed;
}

export default function App() {
  const [token, setToken] = useState("");
  const [tokenEpoch, setTokenEpoch] = useState(0);
  const [initialConversation] = useState<LocalConversation>(() =>
    createConversation(),
  );
  const [conversations, setConversations] = useState<LocalConversation[]>([
    initialConversation,
  ]);
  const [activeId, setActiveId] = useState(initialConversation.id);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<UiError | null>(null);

  const activeConversation =
    conversations.find((c) => c.id === activeId) ?? conversations[0];

  const updateConversation = (
    id: string,
    updater: (conversation: LocalConversation) => LocalConversation,
  ) => {
    setConversations((prev) =>
      prev.map((c) => (c.id === id ? updater(c) : c)),
    );
  };

  const handleNewConversation = () => {
    const conversation = createConversation();
    setConversations((prev) => [...prev, conversation]);
    setActiveId(conversation.id);
    setError(null);
  };

  const performTurn = async (
    conversationId: string,
    message: string,
    existingTurnId: string | null,
  ) => {
    if (sending) {
      return;
    }
    const conversation = conversations.find((c) => c.id === conversationId);
    if (!conversation) {
      return;
    }
    setSending(true);
    setError(null);
    // Omit session_id before the first turn of a conversation (§1.2);
    // never send "" (it would resolve to unknown -> 404).
    const request: ChatRequest = conversation.sessionId
      ? { message, session_id: conversation.sessionId }
      : { message };
    try {
      const response = await sendChatMessage(token, request);
      updateConversation(conversationId, (current) => ({
        ...current,
        sessionId: response.session_id,
        status: "open",
        label:
          current.turns.length === 0
            ? truncateLabel(message)
            : current.label,
        turns:
          existingTurnId !== null
            ? current.turns.map((turn) =>
                turn.id === existingTurnId
                  ? { ...turn, response, failed: false }
                  : turn,
              )
            : [
                ...current.turns,
                { id: newId(), userMessage: message, response, failed: false },
              ],
      }));
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : new ApiError(0);
      const clearsSession = apiError.status === 403 || apiError.status === 404;
      updateConversation(conversationId, (current) => ({
        ...current,
        sessionId: clearsSession ? null : current.sessionId,
        status: clearsSession ? "closed" : current.status,
        label:
          current.turns.length === 0
            ? truncateLabel(message)
            : current.label,
        turns:
          existingTurnId !== null
            ? current.turns
            : [
                ...current.turns,
                {
                  id: newId(),
                  userMessage: message,
                  response: null,
                  failed: apiError.status === 500 || apiError.status === 0,
                },
              ],
      }));
      setError(toUiError(apiError));
    } finally {
      setSending(false);
    }
  };

  const handleSend = (message: string) => {
    void performTurn(activeConversation.id, message, null);
  };

  const handleRetry = (turnId: string) => {
    const turn = activeConversation.turns.find((t) => t.id === turnId);
    if (!turn) {
      return;
    }
    void performTurn(activeConversation.id, turn.userMessage, turnId);
  };

  const handleTokenChange = (value: string) => {
    setToken(value);
    // Settings are per-account: a token switch resets dirty/echo state (§8).
    setTokenEpoch((epoch) => epoch + 1);
  };

  const handleSettingsError = (apiError: ApiError) => {
    setError(toUiError(apiError));
  };

  return (
    <div
      style={{
        fontFamily: "system-ui,sans-serif",
        padding: 24,
        display: "flex",
        flexDirection: "column",
        gap: 16,
      }}
    >
      <header>
        <h1>desafio-2 — Agente x402</h1>
        <div>
          <label htmlFor="access-token">Token de acesso</label>{" "}
          <input
            id="access-token"
            type="password"
            autoComplete="off"
            value={token}
            onChange={(event) => handleTokenChange(event.target.value)}
          />
        </div>
      </header>

      {error !== null ? (
        <div aria-live="polite" style={{ border: "1px solid #a00", padding: 10 }}>
          <span>{error.message} </span>
          {error.offerNewConversation ? (
            <button type="button" onClick={handleNewConversation}>
              Nova conversa
            </button>
          ) : null}{" "}
          <button type="button" onClick={() => setError(null)}>
            Fechar
          </button>
        </div>
      ) : null}

      <main style={{ display: "flex", gap: 24, flexWrap: "wrap" }}>
        <ChatPanel
          conversations={conversations}
          activeConversation={activeConversation}
          sending={sending}
          onSelectConversation={setActiveId}
          onNewConversation={handleNewConversation}
          onSend={handleSend}
          onRetry={handleRetry}
        />
        <SettingsPanel
          token={token}
          resetEpoch={tokenEpoch}
          onError={handleSettingsError}
        />
      </main>
    </div>
  );
}
