// WS progress client (Plan 67 S5c): a singleton-per-session manager
// that consumes worker progress frames (§14.1) into the thinking
// bubble. Poll stays the ONLY terminal-outcome truth (Q12): frames
// only update the live progress line while a turn is sending, and
// any WS failure silently degrades to poll-only. Auth rides the
// query string (`?token=<Cognito ID token>`, §13.2) because browsers
// cannot set an Authorization header on a WebSocket handshake; the
// token is never logged (no console.* in this module) and never
// persisted. The token resolver is caller-owned (App's refresh-then-
// held-fallback resolver is reused verbatim; no expiry logic here).

import type { WsProgressFrame, WsProgressPhase } from "../types";

const PROGRESS_PHASES: ReadonlySet<string> = new Set([
  "start",
  "done",
  "blocked",
]);

/**
 * Pure frame parser (§14.1): accepts only a string that JSON-parses
 * to an object with type "progress", integer seq >= 1, non-empty
 * string task_id, string tool (empty tolerated), phase in
 * {start, done, blocked}, non-empty string message, and string ts.
 * Anything else returns null. Never throws.
 */
export function parseProgressFrame(data: unknown): WsProgressFrame | null {
  if (typeof data !== "string") {
    return null;
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(data) as unknown;
  } catch {
    return null;
  }
  if (parsed === null || typeof parsed !== "object" || Array.isArray(parsed)) {
    return null;
  }
  const record = parsed as Record<string, unknown>;
  if (record.type !== "progress") {
    return null;
  }
  if (
    typeof record.seq !== "number" ||
    !Number.isInteger(record.seq) ||
    record.seq < 1
  ) {
    return null;
  }
  if (typeof record.task_id !== "string" || record.task_id.length === 0) {
    return null;
  }
  if (typeof record.tool !== "string") {
    return null;
  }
  if (
    typeof record.phase !== "string" ||
    !PROGRESS_PHASES.has(record.phase)
  ) {
    return null;
  }
  if (typeof record.message !== "string" || record.message.length === 0) {
    return null;
  }
  if (typeof record.ts !== "string") {
    return null;
  }
  return {
    type: "progress",
    seq: record.seq,
    task_id: record.task_id,
    tool: record.tool,
    phase: record.phase as WsProgressPhase,
    message: record.message,
    ts: record.ts,
  };
}

/**
 * Pure URL builder: trims, strips trailing slashes, prepends wss://
 * when the base has no scheme (the deployed BuyerWsUrl output is
 * scheme-less), then appends the token query parameter encoded.
 */
export function buildWsUrl(wsUrl: string, token: string): string {
  const trimmed = wsUrl.trim().replace(/\/+$/, "");
  const withScheme = trimmed.includes("://") ? trimmed : `wss://${trimmed}`;
  const separator = withScheme.includes("?") ? "&" : "?";
  return `${withScheme}${separator}token=${encodeURIComponent(token)}`;
}

/**
 * Minimal structural socket type, DOM-typed so the real WebSocket is
 * assignable and tests can substitute a fake.
 */
export interface WebSocketLike {
  readonly readyState: number;
  onopen: ((event: Event) => void) | null;
  onclose: ((event: CloseEvent) => void) | null;
  onerror: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent) => void) | null;
  close(): void;
}

export interface ChatProgressManager {
  ensureConnected(): void;
  close(): void;
  setActiveTask(taskId: string | null): void;
}

export interface ChatProgressManagerOptions {
  wsUrl: string | null;
  resolveToken: () => Promise<string>;
  onProgress: (frame: WsProgressFrame) => void;
  webSocketFactory?: (url: string) => WebSocketLike;
  reconnectBackoffMs?: number;
}

const DEFAULT_RECONNECT_BACKOFF_MS = 1000;

function defaultWebSocketFactory(url: string): WebSocketLike {
  if (typeof WebSocket === "undefined") {
    throw new Error("WebSocket unavailable");
  }
  return new WebSocket(url);
}

export function createChatProgressManager(
  options: ChatProgressManagerOptions,
): ChatProgressManager {
  const configuredUrl = options.wsUrl?.trim() ?? "";
  const factory = options.webSocketFactory ?? defaultWebSocketFactory;
  const backoffMs = options.reconnectBackoffMs ?? DEFAULT_RECONNECT_BACKOFF_MS;

  let socket: WebSocketLike | null = null;
  let connectInFlight = false;
  let epoch = 0;
  let activeTaskId: string | null = null;
  let reconnectAttempted = false;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  const lastSeqByTask = new Map<string, number>();

  const clearReconnectTimer = () => {
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  };

  const detachHandlers = (target: WebSocketLike) => {
    // A hostile socket must never break close/failure handling:
    // each handler is detached under its own guard so one throwing
    // assignment cannot skip the remaining handlers.
    for (const handler of ["onopen", "onclose", "onerror", "onmessage"] as const) {
      try {
        target[handler] = null;
      } catch {
        // Intentionally silent: detachment is best-effort.
      }
    }
  };

  const connect = () => {
    if (configuredUrl.length === 0) {
      return;
    }
    if (socket !== null || connectInFlight || reconnectTimer !== null) {
      return;
    }
    connectInFlight = true;
    const epochSnapshot = epoch;
    void (async () => {
      let token: string;
      try {
        token = await options.resolveToken();
      } catch {
        if (epochSnapshot === epoch) {
          connectInFlight = false;
        }
        return;
      }
      if (epochSnapshot !== epoch) {
        // close() bumped the epoch while the token was resolving;
        // it already reset connectInFlight for the new epoch.
        return;
      }
      connectInFlight = false;
      if (typeof token !== "string" || token.trim().length === 0) {
        return;
      }
      if (socket !== null) {
        return;
      }
      let created: WebSocketLike;
      try {
        created = factory(buildWsUrl(configuredUrl, token));
      } catch {
        return;
      }
      if (!created) {
        return;
      }
      socket = created;
      let opened = false;

      const handleFailure = () => {
        if (epochSnapshot !== epoch || socket !== created) {
          return;
        }
        const wasOpened = opened;
        socket = null;
        detachHandlers(created);
        if (!wasOpened) {
          // CONNECTING failure (incl. handshake 403): silent degrade
          // to poll-only, never a reconnect storm and never a retry
          // of a reconnect attempt that failed before open.
          return;
        }
        if (reconnectAttempted) {
          return;
        }
        reconnectAttempted = true;
        reconnectTimer = setTimeout(() => {
          reconnectTimer = null;
          if (epochSnapshot !== epoch) {
            return;
          }
          connect();
        }, backoffMs);
      };

      created.onopen = () => {
        if (epochSnapshot !== epoch || socket !== created) {
          return;
        }
        opened = true;
        // Successful open clears the reconnect budget: a later
        // disconnect is a new episode and may reconnect once again.
        reconnectAttempted = false;
      };
      created.onclose = handleFailure;
      created.onerror = handleFailure;
      created.onmessage = (event) => {
        if (epochSnapshot !== epoch || socket !== created) {
          return;
        }
        const frame = parseProgressFrame(event.data);
        if (frame === null) {
          return;
        }
        if (frame.task_id !== activeTaskId) {
          return;
        }
        const lastSeq = lastSeqByTask.get(frame.task_id) ?? 0;
        if (frame.seq <= lastSeq) {
          return;
        }
        lastSeqByTask.set(frame.task_id, frame.seq);
        try {
          options.onProgress(frame);
        } catch {
          // A throwing consumer must never break frame intake.
        }
      };
    })();
  };

  return {
    ensureConnected(): void {
      try {
        connect();
      } catch {
        // Fire-and-forget contract: never throws to the caller.
      }
    },
    close(): void {
      epoch += 1;
      connectInFlight = false;
      reconnectAttempted = false;
      clearReconnectTimer();
      activeTaskId = null;
      lastSeqByTask.clear();
      const current = socket;
      socket = null;
      if (current !== null) {
        detachHandlers(current);
        try {
          current.close();
        } catch {
          // Intentional close is best-effort and always silent.
        }
      }
    },
    setActiveTask(taskId: string | null): void {
      activeTaskId = taskId;
    },
  };
}
