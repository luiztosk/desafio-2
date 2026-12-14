// Composition root (Plan 30 §2, Plan 55 §D6): auth view state machine
// (signIn -> newPassword -> authenticated) with memory-only ID token,
// plus in-memory conversation state preserved across view switches.
// Sends go through apiClient only; Amplify goes through lib/auth only.

import { useRef, useState } from "react";
import ChatPanel from "./components/ChatPanel";
import type { LocalConversation } from "./components/ChatPanel";
import { createConversation, newId, projectHistory } from "./components/ChatPanel";
import SettingsPanel from "./components/SettingsPanel";
import AuthScreen from "./components/AuthScreen";
import AdminInvitePanel from "./components/AdminInvitePanel";
import TracePanel from "./components/TracePanel";
import CollapsiblePanel from "./components/CollapsiblePanel";
import AccountPanel from "./components/AccountPanel";
import UserWidget from "./components/UserWidget";
import { Button } from "./components/ui/button";
import { ApiError, loadSession, loadSessions, sendChatMessage } from "./apiClient";
import type { ChatRequest } from "./types";
import { appConfig } from "./lib/app-config";
import {
  configureAuth,
  confirmNewPassword,
  fetchIdToken,
  signInWithEmail,
  signOutUser,
} from "./lib/auth";
import type { SignInRoute } from "./lib/auth-steps";
import { decodeIdTokenClaims, emailFromClaims, hasAdminGroup } from "./lib/id-token";

// Configure once at boot. Memory-only (§D3): configure-time cleanup of
// Amplify's persisted keys; the app itself never restores a session at
// boot and always starts on the sign-in view.
configureAuth();

// Local-dev shim gate (Plan 55 §D6): only outside production builds and
// only when no Cognito config exists. The shim UI itself is statically
// gated on import.meta.env.DEV inside AuthScreen.
const devTokenEnabled =
  import.meta.env.DEV && !appConfig.configured;

type AuthView = "signIn" | "newPassword" | "authenticated";

interface UiError {
  message: string;
  offerNewConversation: boolean;
}

// §2.4 fixed pt-BR copy per error class; never raw server JSON, never
// inferred cross-account data (ACC-066 UI leg). The 401 leg is kept for
// completeness, but authenticated-flow 401s are routed to the
// session-expired sign-in screen before reaching this copy (§D6).
function toUiError(error: ApiError): UiError {
  switch (error.status) {
    case 401:
      return {
        message: "Sua sessão expirou. Entre novamente.",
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

// Generic credential copy: never reveal whether the account exists (§D6).
function toSignInErrorMessage(error: unknown): string {
  const name = error instanceof Error ? error.name : "";
  if (
    name === "NotAuthorizedException" ||
    name === "UserNotFoundException"
  ) {
    return "E-mail ou senha inválidos.";
  }
  return "Não foi possível entrar. Tente novamente.";
}

function truncateLabel(text: string): string {
  const trimmed = text.trim();
  return trimmed.length > 40 ? `${trimmed.slice(0, 40)}…` : trimmed;
}

export default function App() {
  const [authView, setAuthView] = useState<AuthView>("signIn");
  const [idToken, setIdToken] = useState<string | null>(null);
  const [isAdmin, setIsAdmin] = useState(false);
  const [accountEmail, setAccountEmail] = useState<string | null>(null);
  const [authSubmitting, setAuthSubmitting] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [tokenEpoch, setTokenEpoch] = useState(0);
  // Synchronous epoch mirror (Plan 69 §D-E): stale list/detail fetches
  // resolving after an account switch are compared against this ref.
  const tokenEpochRef = useRef(0);
  const detailInFlightRef = useRef<Set<string>>(new Set());
  const [initialConversation] = useState<LocalConversation>(() =>
    createConversation(),
  );
  const [conversations, setConversations] = useState<LocalConversation[]>([
    initialConversation,
  ]);
  const [activeId, setActiveId] = useState(initialConversation.id);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<UiError | null>(null);
  const [sidePanelOpen, setSidePanelOpen] = useState(false);

  const activeConversation =
    conversations.find((c) => c.id === activeId) ?? conversations[0];

  // Held token plus its cosmetic admin flag (§D5.3, from UNVERIFIED
  // claims). Callers own tokenEpoch: login/sign-out bump it, a
  // same-account refresh (resolveToken) does not.
  const setHeldToken = (tokenValue: string | null) => {
    setIdToken(tokenValue);
    const claims = decodeIdTokenClaims(tokenValue ?? "");
    setIsAdmin(hasAdminGroup(claims));
    setAccountEmail(emailFromClaims(claims));
  };

  // Applies a freshly signed-in token: admin flag comes from the
  // UNVERIFIED claims (cosmetic hiding only, §D5.3). Token switch
  // resets SettingsPanel dirty/echo state via the epoch (§8).
  const applySignedInToken = (tokenValue: string | null) => {
    setHeldToken(tokenValue);
    setTokenEpoch((epoch) => epoch + 1);
    tokenEpochRef.current += 1;
    // Fresh sign-in starts a clean local slate, then hydrates the
    // account's server sessions as unhydrated stubs (Plan 69 §D-E).
    const placeholder = createConversation();
    setConversations([placeholder]);
    setActiveId(placeholder.id);
    detailInFlightRef.current.clear();
    if (tokenValue) {
      hydrateSessions(tokenValue, placeholder);
    }
  };

  const clearSession = () => {
    setHeldToken(null);
    setTokenEpoch((epoch) => epoch + 1);
    tokenEpochRef.current += 1;
  };

  // List hydrate (Plan 69 §D-E): fetch own summaries with the just-
  // fetched token and merge stubs — the untouched placeholder is
  // dropped (newest stub becomes active); a placeholder the user
  // already sent from is kept and stubs append after it.
  const hydrateSessions = (tokenValue: string, placeholder: LocalConversation) => {
    const epochSnapshot = tokenEpochRef.current;
    void (async () => {
      try {
        const response = await loadSessions(tokenValue);
        if (tokenEpochRef.current !== epochSnapshot) {
          return;
        }
        const stubs: LocalConversation[] = response.sessions.map((summary) => ({
          id: newId(),
          label: truncateLabel(summary.title) || "Nova conversa",
          sessionId: summary.session_id,
          status: "open",
          turns: [],
          hydrated: false,
        }));
        setConversations((prev) => {
          const knownSessions = new Set(
            prev
              .map((conversation) => conversation.sessionId)
              .filter((sessionId) => sessionId !== null),
          );
          const fresh = stubs.filter(
            (stub) => stub.sessionId !== null && !knownSessions.has(stub.sessionId),
          );
          const placeholderNow = prev.find((c) => c.id === placeholder.id);
          const untouched =
            placeholderNow !== undefined &&
            placeholderNow.turns.length === 0 &&
            placeholderNow.sessionId === null &&
            placeholderNow.label === "Nova conversa";
          if (untouched && fresh.length > 0) {
            setActiveId(fresh[0].id);
            return [...prev.filter((c) => c.id !== placeholder.id), ...fresh];
          }
          return [...prev, ...fresh];
        });
      } catch (caught) {
        if (tokenEpochRef.current !== epochSnapshot) {
          return;
        }
        const apiError = caught instanceof ApiError ? caught : new ApiError(0);
        if (apiError.status === 401) {
          void handleSessionExpired();
          return;
        }
        setError(toUiError(apiError));
      }
    })();
  };

  // 401 truth (§D6): drop the session, return to sign-in with fixed
  // copy. Local transcript state is preserved in App.
  const handleSessionExpired = async () => {
    clearSession();
    setAuthView("signIn");
    setAuthError("Sua sessão expirou. Entre novamente.");
    await signOutUser();
  };

  const handleRoute = async (route: SignInRoute) => {
    switch (route.kind) {
      case "signedIn": {
        const tokenValue = await fetchIdToken();
        applySignedInToken(tokenValue);
        setAuthError(null);
        setAuthView("authenticated");
        break;
      }
      case "newPasswordRequired":
        setAuthError(null);
        setAuthView("newPassword");
        break;
      case "unsupported":
        setAuthView("signIn");
        setAuthError(
          `Não foi possível entrar. Etapa não suportada: ${route.step}.`,
        );
        break;
    }
  };

  // Shared sign-in / new-password attempt: every result routes
  // through handleRoute (routeSignIn); a thrown error returns to the
  // attempt's own form with generic credential copy (§D6).
  const runAuthAttempt = (
    attempt: () => Promise<SignInRoute>,
    errorView: "signIn" | "newPassword",
  ) => {
    setAuthSubmitting(true);
    setAuthError(null);
    void (async () => {
      try {
        const route = await attempt();
        await handleRoute(route);
      } catch (caught) {
        setAuthView(errorView);
        setAuthError(toSignInErrorMessage(caught));
      } finally {
        setAuthSubmitting(false);
      }
    })();
  };

  const handleSignIn = (email: string, password: string) => {
    runAuthAttempt(() => signInWithEmail(email, password), "signIn");
  };

  const handleConfirmNewPassword = (newPassword: string) => {
    runAuthAttempt(() => confirmNewPassword(newPassword), "newPassword");
  };

  const handleDevToken = (tokenValue: string) => {
    applySignedInToken(tokenValue);
    setAuthError(null);
    setAuthView("authenticated");
  };

  const handleSignOut = () => {
    void signOutUser();
    clearSession();
    setAuthView("signIn");
    setAuthError(null);
  };

  // Refresh at send time (§D6): Amplify's session is the source when
  // configured; the held token is the fallback (and the dev-shim path).
  // A refresh is the same account, so it does not bump tokenEpoch.
  const resolveToken = async (): Promise<string> => {
    if (appConfig.configured) {
      let fresh: string | null = null;
      try {
        fresh = await fetchIdToken();
      } catch {
        fresh = null;
      }
      if (fresh) {
        if (fresh !== idToken) {
          setHeldToken(fresh);
        }
        return fresh;
      }
    }
    return idToken ?? "";
  };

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
      const authToken = await resolveToken();
      const response = await sendChatMessage(authToken, request);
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
                {
                  id: newId(),
                  userMessage: message,
                  response,
                  failed: false,
                  createdAt: Date.now(),
                },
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
                  createdAt: Date.now(),
                },
              ],
      }));
      if (apiError.status === 401) {
        // Failed turn stays appended above (transcript preserved);
        // the view returns to sign-in with session-expired copy.
        void handleSessionExpired();
      } else {
        setError(toUiError(apiError));
      }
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

  // Settings/invite panels: 401 expires the session (§D6); every other
  // class keeps the existing banner behavior.
  const handlePanelError = (apiError: ApiError) => {
    if (apiError.status === 401) {
      void handleSessionExpired();
      return;
    }
    setError(toUiError(apiError));
  };

  // Lazy detail load on first select of an unhydrated server stub
  // (Plan 69 §D-E), guarded against duplicate in-flight fetches.
  // Loaded-but-empty transcripts stay hydrated (no refetch loop);
  // transient failures stay unhydrated so a reselect retries.
  const handleSelectConversation = (conversationId: string) => {
    setActiveId(conversationId);
    const conversation = conversations.find((c) => c.id === conversationId);
    if (
      !conversation ||
      conversation.sessionId === null ||
      conversation.hydrated !== false ||
      detailInFlightRef.current.has(conversationId)
    ) {
      return;
    }
    const sessionId = conversation.sessionId;
    const epochSnapshot = tokenEpochRef.current;
    detailInFlightRef.current.add(conversationId);
    void (async () => {
      try {
        const freshToken = await resolveToken();
        if (tokenEpochRef.current !== epochSnapshot) {
          return;
        }
        const detail = await loadSession(freshToken, sessionId);
        if (tokenEpochRef.current !== epochSnapshot) {
          return;
        }
        const turns = projectHistory(detail);
        updateConversation(conversationId, (current) => ({
          ...current,
          turns,
          hydrated: true,
        }));
      } catch (caught) {
        if (tokenEpochRef.current !== epochSnapshot) {
          return;
        }
        const apiError = caught instanceof ApiError ? caught : new ApiError(0);
        if (apiError.status === 401) {
          void handleSessionExpired();
          return;
        }
        if (apiError.status === 403 || apiError.status === 404) {
          updateConversation(conversationId, (current) => ({
            ...current,
            status: "closed",
            hydrated: true,
          }));
        }
        setError(toUiError(apiError));
      } finally {
        detailInFlightRef.current.delete(conversationId);
      }
    })();
  };

  if (authView !== "authenticated") {
    return (
      <div className="auth-shell">
        <div className="auth-card">
          <h1 className="app-title">desafio-2 — Agente x402</h1>
          <AuthScreen
            mode={authView}
            submitting={authSubmitting}
            error={authError}
            authNotConfigured={!appConfig.configured && !import.meta.env.DEV}
            devTokenEnabled={devTokenEnabled}
            onSignIn={handleSignIn}
            onConfirmNewPassword={handleConfirmNewPassword}
            onDevToken={handleDevToken}
          />
        </div>
      </div>
    );
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <h1 className="app-title">desafio-2 — Agente x402</h1>
        <UserWidget
          email={accountEmail}
          isAdmin={isAdmin}
          open={sidePanelOpen}
          onToggle={() => setSidePanelOpen((prev) => !prev)}
        />
      </header>

      {error !== null ? (
        <div role="alert" className="error-banner">
          <span>{error.message} </span>
          {error.offerNewConversation ? (
            <Button
              type="button"
              variant="secondary"
              className="btn-secondary"
              onClick={handleNewConversation}
            >
              Começar outra conversa
            </Button>
          ) : null}{" "}
          <Button
            type="button"
            variant="secondary"
            className="btn-secondary"
            onClick={() => setError(null)}
          >
            Fechar
          </Button>
        </div>
      ) : null}

      <main className="app-main">
        <ChatPanel
          conversations={conversations}
          activeConversation={activeConversation}
          sending={sending}
          onSelectConversation={handleSelectConversation}
          onNewConversation={handleNewConversation}
          onSend={handleSend}
          onRetry={handleRetry}
        />
        <aside
          className="side-panel"
          id="side-panel"
          aria-label="Painel do usuário"
          hidden={!sidePanelOpen}
        >
          <div className="side-panel-header">
            <h2 className="side-panel-title">Painel</h2>
            <button
              type="button"
              className="btn-secondary side-panel-close"
              aria-label="Fechar painel"
              onClick={() => setSidePanelOpen(false)}
            >
              Fechar
            </button>
          </div>
          <AccountPanel
            email={accountEmail}
            isAdmin={isAdmin}
            onSignOut={handleSignOut}
          />
          <CollapsiblePanel panelId="panel-settings" title="Configurações">
            <SettingsPanel
              token={idToken ?? ""}
              resolveToken={resolveToken}
              resetEpoch={tokenEpoch}
              onError={handlePanelError}
            />
          </CollapsiblePanel>
          {isAdmin ? (
            <CollapsiblePanel panelId="panel-invites" title="Convidar usuário">
              <AdminInvitePanel
                token={idToken ?? ""}
                onError={handlePanelError}
              />
            </CollapsiblePanel>
          ) : null}
          <CollapsiblePanel panelId="panel-traces" title="Traces">
            <TracePanel
              token={idToken ?? ""}
              resolveToken={resolveToken}
              onError={handlePanelError}
            />
          </CollapsiblePanel>
        </aside>
      </main>
    </div>
  );
}
