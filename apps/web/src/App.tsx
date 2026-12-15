// Composition root (Plan 30 §2, Plan 55 §D6): auth view state machine
// (signIn -> newPassword -> authenticated) with memory-only ID token,
// plus in-memory conversation state preserved across view switches.
// Sends go through apiClient only; Amplify goes through lib/auth only.

import { useEffect, useRef, useState } from "react";
import ChatPanel from "./components/ChatPanel";
import type { LocalConversation } from "./components/ChatPanel";
import { createConversation, newId, projectHistory } from "./components/ChatPanel";
import AccountSheet from "./components/AccountSheet";
import { ActivityIcon } from "./components/AuthoredIcons";
import TracePanel, { useTracesState } from "./components/TracePanel";
import AuthScreen from "./components/AuthScreen";
import { Button } from "./components/ui/button";
import { ApiError, createChatTask, getChatTask, loadSession, loadSessions, setSessionStarred } from "./apiClient";
import { pollChatTask } from "./lib/chatPolling";
import { createChatProgressManager } from "./lib/chatProgressWs";
import type { ChatProgressManager } from "./lib/chatProgressWs";
import type { ChatRequest, WsProgressFrame } from "./types";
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

// Stable starred-first partition (Plan 80 §B.7.8): starred group
// first, relative order preserved within each group.
function stableStarredFirst(
  convs: LocalConversation[],
): LocalConversation[] {
  return [
    ...convs.filter((c) => c.starred),
    ...convs.filter((c) => !c.starred),
  ];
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
  // Latest token resolver + active poll cancel (Plan 63 §20 pins 4-6):
  // a poll spans renders, so it must never close over a stale token.
  const resolveTokenRef = useRef<() => Promise<string>>(async () => "");
  // Traces split auto-refresh seam (Plan 80 FE-2): performTurn spans
  // renders, so it reads the open flag + loader through refs (same
  // pattern as resolveTokenRef) instead of closing over stale values.
  // The loader ref is re-pointed every render at the hook call below.
  const tracesOpenRef = useRef(false);
  const loadTracesRef = useRef<() => Promise<void>>(async () => {});
  const pollCancelRef = useRef<(() => void) | null>(null);
  const unmountedRef = useRef(false);
  // WS progress singleton (Plan 67 S5c): created once here in the
  // composition root via lazy ref init — never per component. Frames
  // only update the live thinking line while sending; poll remains
  // the ONLY terminal-outcome truth (Q12), and any WS failure is
  // invisible (the manager silently degrades to poll-only).
  const chatProgressRef = useRef<ChatProgressManager | null>(null);
  const activeProgressTaskRef = useRef<string | null>(null);
  const [thinkingText, setThinkingText] = useState<string | null>(null);
  if (chatProgressRef.current === null) {
    chatProgressRef.current = createChatProgressManager({
      wsUrl: appConfig.wsUrl,
      resolveToken: () => resolveTokenRef.current(),
      onProgress: (frame: WsProgressFrame) => {
        // Belt-and-braces on top of the manager's own active-task
        // filter (stale socket epochs). The rendered copy is the
        // server pt-BR message verbatim — never the raw tool name.
        if (frame.task_id === activeProgressTaskRef.current) {
          setThinkingText(frame.message);
        }
      },
    });
  }
  const chatProgress = chatProgressRef.current;

  const closeProgressSocket = () => {
    chatProgress.close();
    activeProgressTaskRef.current = null;
    setThinkingText(null);
  };

  const clearActiveProgressTask = () => {
    chatProgress.setActiveTask(null);
    activeProgressTaskRef.current = null;
    setThinkingText(null);
  };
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
  // Traces split visibility (Plan 80 FE-2): closed = chat full width
  // exactly as before; open = 57/43 split (desktop) / stacked (mobile).
  const [tracesOpen, setTracesOpen] = useState(false);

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
    setTracesOpen(false);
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
    // Covers sign-out AND session-expired (both funnel here): the WS
    // socket closes with the session and thinking text never leaks
    // into the next account/turn (Plan 67 S5c lifecycle (b)).
    closeProgressSocket();
    setHeldToken(null);
    setTokenEpoch((epoch) => epoch + 1);
    tokenEpochRef.current += 1;
    setTracesOpen(false);
  };

  // List hydrate (Plan 69 §D-E): fetch own summaries with the just-
  // fetched token and merge stubs — the untouched placeholder is
  // dropped and the newest stub becomes active (auto-opened once);
  // a placeholder the user already sent from is kept and stubs
  // append after it.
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
          starred: summary.starred ?? false,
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
          // Untouched = the fresh placeholder was never used: no
          // turns and no server session yet. Its label comes from
          // createConversation ("Sem mensagens ainda"), so it must
          // not gate this check.
          const untouched =
            placeholderNow !== undefined &&
            placeholderNow.turns.length === 0 &&
            placeholderNow.sessionId === null;
          if (untouched && fresh.length > 0) {
            const newest = fresh[0];
            setActiveId(newest.id);
            // Auto-open ONLY the auto-activated newest stub, once
            // (all other stubs stay lazy on first select). The
            // loader's in-flight guard dedupes any repeat invocation
            // of this updater; its token is the list fetch's
            // just-signed-in value, supplied explicitly.
            if (newest.sessionId !== null) {
              loadConversationDetail(
                newest.id,
                newest.sessionId,
                epochSnapshot,
                () => tokenValue,
              );
            }
            return [...prev.filter((c) => c.id !== placeholder.id), ...fresh];
          }
          return [...prev, ...fresh];
        });
      } catch (caught) {
        const apiError = backgroundError(caught, epochSnapshot);
        if (apiError === null) {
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

  // Shared background-fetch error guard (Plan 69 §D-E): a stale epoch
  // snapshot stops silently; a 401 routes to session-expired. Returns
  // the normalized ApiError when the caller handles it inline, or
  // null when the caller must stop.
  const backgroundError = (
    caught: unknown,
    epochSnapshot: number,
  ): ApiError | null => {
    if (tokenEpochRef.current !== epochSnapshot) {
      return null;
    }
    const apiError = caught instanceof ApiError ? caught : new ApiError(0);
    if (apiError.status === 401) {
      void handleSessionExpired();
      return null;
    }
    return apiError;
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

  // Fresh resolver every render so a long poll never uses a stale token.
  resolveTokenRef.current = resolveToken;

  // Cancel any active poll on unmount; no state updates after cancel.
  useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
      pollCancelRef.current?.();
      pollCancelRef.current = null;
      chatProgress.close();
    };
  }, [chatProgress]);

  // WS connect when entering the authenticated shell (Plan 67 S5c
  // lifecycle (a)): the manager resolves a fresh token itself via
  // resolveTokenRef (refresh-then-held fallback, dev-shim included)
  // and stays silently inert when no wsUrl is configured.
  useEffect(() => {
    if (authView === "authenticated") {
      chatProgress.ensureConnected();
    }
  }, [authView, chatProgress]);

  const updateConversation = (
    id: string,
    updater: (conversation: LocalConversation) => LocalConversation,
  ) => {
    setConversations((prev) =>
      prev.map((c) => (c.id === id ? updater(c) : c)),
    );
  };

  // Star toggle (Plan 80 §B.7.8): optimistic flip + stable
  // starred-first partition; the server echo wins when present
  // (absent echo keeps the optimistic value, §B.7.7(iv) precedent);
  // errors roll back to the pre-toggle snapshot wholesale, except
  // 401 which routes through the session-expired funnel. A settle
  // after an account switch (epoch change) is ignored entirely.
  const toggleStarred = (id: string) => {
    const conv = conversations.find((c) => c.id === id);
    if (!conv || conv.sessionId === null || !idToken) {
      return;
    }
    const sessionId = conv.sessionId;
    const token = idToken;
    const epochSnapshot = tokenEpochRef.current;
    const snapshot = conversations;
    const next = !(conv.starred ?? false);
    setConversations((prev) =>
      stableStarredFirst(
        prev.map((c) => (c.id === id ? { ...c, starred: next } : c)),
      ),
    );
    void (async () => {
      try {
        const echo = await setSessionStarred(token, sessionId, next);
        if (tokenEpochRef.current !== epochSnapshot) {
          return;
        }
        if (
          echo &&
          typeof echo.starred === "boolean" &&
          echo.starred !== next
        ) {
          setConversations((prev) =>
            stableStarredFirst(
              prev.map((c) =>
                c.id === id ? { ...c, starred: echo.starred } : c,
              ),
            ),
          );
        }
      } catch (err) {
        if (tokenEpochRef.current !== epochSnapshot) {
          return;
        }
        if (err instanceof ApiError && err.status === 401) {
          void handleSessionExpired();
          return;
        }
        setConversations(snapshot);
      }
    })();
  };

  const handleNewConversation = () => {
    // New chat closes the progress socket (Plan 67 S5c lifecycle
    // (d)); the next turn's ensureConnected reopens it fresh.
    closeProgressSocket();
    const conversation = createConversation();
    setConversations((prev) => [conversation, ...prev]);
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
    const isFirstTurn = conversation.turns.length === 0;
    // Omit session_id before the first turn of a conversation (§1.2);
    // never send "" (it would resolve to unknown -> 404).
    const request: ChatRequest = conversation.sessionId
      ? { message, session_id: conversation.sessionId }
      : { message };
    const turnId = existingTurnId ?? newId();
    setSending(true);
    setError(null);
    // Thinking text resets at every turn start, retry included
    // (Plan 67 S5c lifecycle (e)): it must never outlive its turn.
    setThinkingText(null);
    // Pending turn appears immediately (Plan 63 §20 pin 5): a retry
    // resets its existing turn instead of appending a second bubble.
    updateConversation(conversationId, (current) => ({
      ...current,
      turns:
        existingTurnId !== null
          ? current.turns.map((turn) =>
              turn.id === turnId
                ? {
                    ...turn,
                    response: null,
                    failed: false,
                    failureMessage: undefined,
                    taskId: undefined,
                    sessionId: undefined,
                  }
                : turn,
            )
          : [
              ...current.turns,
              {
                id: turnId,
                userMessage: message,
                response: null,
                failed: false,
                createdAt: Date.now(),
              },
            ],
    }));
    try {
      const authToken = await resolveTokenRef.current();
      if (unmountedRef.current) {
        return;
      }
      const created = await createChatTask(authToken, request);
      if (unmountedRef.current) {
        return;
      }
      updateConversation(conversationId, (current) => ({
        ...current,
        sessionId: created.session_id,
        status: "open",
        label: isFirstTurn ? truncateLabel(message) : current.label,
        turns: current.turns.map((turn) =>
          turn.id === turnId
            ? { ...turn, taskId: created.task_id, sessionId: created.session_id }
            : turn,
        ),
      }));
      // Task id known (Plan 67 S5c lifecycle (e)): aim progress
      // frames at this task and make sure the socket is connecting
      // (no-op when already open; silent when WS is unconfigured).
      chatProgress.setActiveTask(created.task_id);
      activeProgressTaskRef.current = created.task_id;
      chatProgress.ensureConnected();
      const poll = pollChatTask({
        taskId: created.task_id,
        resolveToken: () => resolveTokenRef.current(),
        getChatTask,
      });
      pollCancelRef.current = poll.cancel;
      const result = await poll.promise;
      if (pollCancelRef.current === poll.cancel) {
        pollCancelRef.current = null;
      }
      if (result.kind === "cancelled") {
        return;
      }
      // Every non-cancelled poll kind is terminal for progress
      // purposes (expired/capped included): thinking text never
      // outlives the turn (Plan 67 S5c lifecycle (f)). The expired
      // leg additionally closes the socket via clearSession below;
      // double-clearing is idempotent-safe.
      clearActiveProgressTask();
      const markFailed = (failureMessage: string | undefined) => {
        updateConversation(conversationId, (current) => ({
          ...current,
          turns: current.turns.map((turn) =>
            turn.id === turnId
              ? { ...turn, response: null, failed: true, failureMessage }
              : turn,
          ),
        }));
      };
      switch (result.kind) {
        case "completed":
          updateConversation(conversationId, (current) => ({
            ...current,
            turns: current.turns.map((turn) =>
              turn.id === turnId
                ? {
                    ...turn,
                    response: result.body,
                    failed: false,
                    failureMessage: undefined,
                    taskId: result.body.task_id,
                    sessionId: result.body.session_id,
                  }
                : turn,
            ),
          }));
          break;
        case "failed":
          markFailed(
            "Algo deu errado ao concluir sua mensagem. Tente novamente.",
          );
          break;
        case "not-found":
          markFailed(
            "Não foi possível encontrar sua mensagem. Tente novamente.",
          );
          break;
        case "other-error":
          markFailed(undefined);
          break;
        case "capped":
          markFailed(
            "Sua mensagem ainda está sendo processada. Se ela não aparecer, tente novamente.",
          );
          break;
        case "expired":
          // Turn stays pending (failed:false); sign-in resets the slate.
          void handleSessionExpired();
          break;
      }
      // Auto-refresh seam (Plan 80 FE-2 ACC-120): every terminal poll
      // kind except expired (session slate resets there) and the
      // early-returned cancelled kind reloads an OPEN split exactly
      // once; a closed split fetches nothing until reopened. Reads
      // completion state only — poll/auth logic is untouched.
      const TERMINAL_REFRESH_KINDS = [
        "completed",
        "failed",
        "not-found",
        "other-error",
        "capped",
      ] as const;
      if (
        TERMINAL_REFRESH_KINDS.includes(
          result.kind as (typeof TERMINAL_REFRESH_KINDS)[number],
        ) &&
        tracesOpenRef.current
      ) {
        void loadTracesRef.current();
      }
    } catch (caught) {
      if (unmountedRef.current) {
        return;
      }
      clearActiveProgressTask();
      const apiError = caught instanceof ApiError ? caught : new ApiError(0);
      const clearsSession = apiError.status === 403 || apiError.status === 404;
      updateConversation(conversationId, (current) => ({
        ...current,
        sessionId: clearsSession ? null : current.sessionId,
        status: clearsSession ? "closed" : current.status,
        label: isFirstTurn ? truncateLabel(message) : current.label,
        turns: current.turns.map((turn) =>
          turn.id === turnId
            ? {
                ...turn,
                response: null,
                failed: apiError.status === 500 || apiError.status === 0,
                failureMessage: undefined,
              }
            : turn,
        ),
      }));
      if (apiError.status === 401) {
        // Failed turn stays appended above (transcript preserved);
        // the view returns to sign-in with session-expired copy.
        void handleSessionExpired();
      } else {
        setError(toUiError(apiError));
      }
    } finally {
      if (!unmountedRef.current) {
        // Final belt (Plan 67 S5c lifecycle (f)): cancelled polls
        // early-return above and still clear here.
        clearActiveProgressTask();
        setSending(false);
      }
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

  // Traces owner (Plan 80 FE-2): mounted in the authenticated shell
  // lifecycle via the epoch slate reset (tokenEpoch bump clears rows
  // and closes the split in applySignedInToken/clearSession), so no
  // rows leak across accounts and no fetch fires with an empty token
  // (the hook never auto-loads; only open/terminal/refresh call it).
  const tracesState = useTracesState({
    token: idToken ?? "",
    resolveToken,
    onError: handlePanelError,
    resetEpoch: tokenEpoch,
    sessionId: activeConversation.sessionId,
  });
  loadTracesRef.current = tracesState.loadTraces;
  tracesOpenRef.current = tracesOpen;

  // Conversation switch while the split is open reloads that
  // conversation's traces; closed = no fetch (ACC-120). Keyed on the
  // conversation id, not sessionId, so first-send session adoption
  // does not double-fetch (the terminal refresh covers that leg).
  useEffect(() => {
    if (!tracesOpenRef.current) {
      return;
    }
    void loadTracesRef.current();
  }, [activeConversation.id]);

  const handleToggleTraces = () => {
    const nextOpen = !tracesOpen;
    setTracesOpen(nextOpen);
    if (nextOpen) {
      void tracesState.loadTraces();
    }
  };

  // Shared detail loader (Plan 69 §D-E): one guarded fetch path for
  // both first-select (click) and hydrate auto-open of the newest
  // stub. The tokenProvider is async on the click path (resolveToken
  // may refresh) and sync on the hydrate path (just-signed-in token
  // supplied explicitly). Epoch snapshots are taken by callers: the
  // click path snapshots at click time, hydrate reuses its list
  // fetch's snapshot. Duplicate in-flight fetches for a conversation
  // are dropped; loaded-but-empty transcripts stay hydrated (no
  // refetch loop); transient failures stay unhydrated so a reselect
  // retries, while 403/404 close the stub as hydrated.
  const loadConversationDetail = (
    conversationId: string,
    sessionId: string,
    epochSnapshot: number,
    tokenProvider: () => string | Promise<string>,
  ) => {
    if (detailInFlightRef.current.has(conversationId)) {
      return;
    }
    detailInFlightRef.current.add(conversationId);
    void (async () => {
      try {
        const freshToken = await tokenProvider();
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
        const apiError = backgroundError(caught, epochSnapshot);
        if (apiError === null) {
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

  // Lazy detail load on first select of an unhydrated server stub
  // (Plan 69 §D-E), delegated to the shared loader.
  const handleSelectConversation = (conversationId: string) => {
    setActiveId(conversationId);
    const conversation = conversations.find((c) => c.id === conversationId);
    if (
      !conversation ||
      conversation.sessionId === null ||
      conversation.hydrated !== false
    ) {
      return;
    }
    loadConversationDetail(
      conversationId,
      conversation.sessionId,
      tokenEpochRef.current,
      () => resolveToken(),
    );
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
        <div className="app-header-actions">
          <button
            type="button"
            className="traces-toggle"
            aria-pressed={tracesOpen}
            aria-label="Traces"
            title="Traces"
            onClick={handleToggleTraces}
          >
            <ActivityIcon />
            <span className="traces-toggle-label">Mostrar traces</span>
          </button>
          <AccountSheet
            token={idToken ?? ""}
            resolveToken={resolveToken}
            resetEpoch={tokenEpoch}
            onError={handlePanelError}
            onSignOut={handleSignOut}
            email={accountEmail}
            isAdmin={isAdmin}
          />
        </div>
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

      <main className={tracesOpen ? "app-main app-main--split" : "app-main"}>
        <ChatPanel
          conversations={conversations}
          activeConversation={activeConversation}
          sending={sending}
          thinkingStatusText={thinkingText ?? undefined}
          onSelectConversation={handleSelectConversation}
          onNewConversation={handleNewConversation}
          onSend={handleSend}
          onRetry={handleRetry}
          onToggleStar={toggleStarred}
        />
        {tracesOpen ? (
          <TracePanel
            state={tracesState}
            turns={activeConversation.turns}
          />
        ) : null}
      </main>
    </div>
  );
}
