// Buyer API client (Plan 30 §4, Plan 55 §D5.1, Plan 62 §6.5): browser
// fetch only, the §1 endpoints (POST /chat, GET/PUT /settings) plus
// POST /admin/invites, typed ApiError mapping per §1.4. Components
// never see raw Response objects. The bearer token is the Cognito ID
// token from the auth layer (lib/auth.ts), held in memory by App.

import { appConfig } from "./lib/app-config";
import type {
  AdminTracesQuery,
  AdminTracesResponse,
  ChatRequest,
  ChatResponse,
  ChatTaskCreated,
  ChatTaskPollBody,
  InviteRequest,
  InviteResponse,
  SessionDetailView,
  SessionSummaryView,
  SessionsResponse,
  SettingsPatch,
  SettingsPayload,
  ToolInfo,
} from "./types";

/** 0 means the fetch itself rejected (network unreachable / CORS-blocked). */
export type ApiErrorStatus = 401 | 403 | 404 | 422 | 500 | 0;

export class ApiError extends Error {
  readonly status: ApiErrorStatus;
  readonly fields?: string[];

  constructor(status: ApiErrorStatus, fields?: string[]) {
    super(`Buyer API request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.fields = fields;
  }
}

// §4 resolution (Plan 55 §D3): runtime config (window.__APP_CONFIG__ via
// appConfig) wins, build-time env is the dev fallback inside appConfig;
// unset falls back to same-origin "/buyer-api" (Vite proxy in
// dev/preview). Trailing slashes are stripped so paths join cleanly.
const BASE_URL =
  (appConfig.buyerApiBaseUrl ?? "/buyer-api").replace(/\/+$/, "") ||
  "/buyer-api";

function authHeaders(token: string): Record<string, string> {
  const trimmed = token.trim();
  return trimmed ? { Authorization: `Bearer ${trimmed}` } : {};
}

/** 422 field names come from the last loc segment of each detail entry (§1.4). */
function fieldsFrom422(body: unknown): string[] {
  if (!body || typeof body !== "object" || !("detail" in body)) {
    return [];
  }
  const detail = (body as { detail: unknown }).detail;
  if (!Array.isArray(detail)) {
    return [];
  }
  const fields: string[] = [];
  for (const item of detail) {
    if (!item || typeof item !== "object" || !("loc" in item)) {
      continue;
    }
    const loc = (item as { loc: unknown }).loc;
    if (!Array.isArray(loc) || loc.length === 0) {
      continue;
    }
    const last = loc[loc.length - 1];
    if (typeof last === "string" && !fields.includes(last)) {
      fields.push(last);
    }
  }
  return fields;
}

async function parseJsonBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) {
    return null;
  }
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return null;
  }
}

async function requestJson<T>(
  path: string,
  init: RequestInit,
  token: string,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE_URL}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(token),
      },
    });
  } catch {
    throw new ApiError(0);
  }
  const body = await parseJsonBody(response);
  if (response.ok) {
    return body as T;
  }
  if (response.status === 401) {
    throw new ApiError(401);
  }
  if (response.status === 403) {
    throw new ApiError(403);
  }
  if (response.status === 404) {
    throw new ApiError(404);
  }
  if (response.status === 422) {
    throw new ApiError(422, fieldsFrom422(body));
  }
  throw new ApiError(500);
}

/** POST /chat — one turn. Omit session_id to create a new session (§1.2). */
export function sendChatMessage(
  token: string,
  request: ChatRequest,
): Promise<ChatResponse> {
  return requestJson<ChatResponse>(
    "/chat",
    { method: "POST", body: JSON.stringify(request) },
    token,
  );
}

/**
 * POST /chat/tasks — create an async chat task (Plan 63 §20 pin 2).
 * sendChatMessage above stays the rollback seam; App uses this path.
 */
export function createChatTask(
  token: string,
  request: ChatRequest,
): Promise<ChatTaskCreated> {
  return requestJson<ChatTaskCreated>(
    "/chat/tasks",
    { method: "POST", body: JSON.stringify(request) },
    token,
  );
}

/** GET /chat/tasks/{id} — poll one async task; the id segment is escaped. */
export function getChatTask(
  token: string,
  taskId: string,
): Promise<ChatTaskPollBody> {
  return requestJson<ChatTaskPollBody>(
    `/chat/tasks/${encodeURIComponent(taskId)}`,
    { method: "GET" },
    token,
  );
}

/** GET /settings — stored settings for the token owner (Plan 62 §6.5). */
export function loadSettings(token: string): Promise<SettingsPayload> {
  return requestJson<SettingsPayload>("/settings", { method: "GET" }, token);
}

/** GET /tools — bare catalog array with enabled flags (Plan 80 §B.7.4). */
export function loadTools(token: string): Promise<ToolInfo[]> {
  return requestJson<ToolInfo[]>("/tools", { method: "GET" }, token);
}

/** PUT /settings — dirty-fields-only body; server partial-merges (§1.3). */
export function saveSettings(
  token: string,
  patch: SettingsPatch,
): Promise<SettingsPayload> {
  return requestJson<SettingsPayload>(
    "/settings",
    { method: "PUT", body: JSON.stringify(patch) },
    token,
  );
}

/** POST /admin/invites — admin-group enforced server-side (§D5.1). */
export function createInvite(
  token: string,
  request: InviteRequest,
): Promise<InviteResponse> {
  return requestJson<InviteResponse>(
    "/admin/invites",
    { method: "POST", body: JSON.stringify(request) },
    token,
  );
}

/** GET /admin/traces — admin-group enforced server-side (Plan 64 §D3). */
export function loadAdminTraces(
  token: string,
  query: AdminTracesQuery,
): Promise<AdminTracesResponse> {
  const params = new URLSearchParams();
  params.set("user_id", query.user_id);
  params.set("limit", String(query.limit));
  return requestJson<AdminTracesResponse>(
    `/admin/traces?${params.toString()}`,
    { method: "GET" },
    token,
  );
}

/** GET /sessions — own summaries newest-first (Plan 69 §D-A). */
export function loadSessions(token: string): Promise<SessionsResponse> {
  return requestJson<SessionsResponse>("/sessions", { method: "GET" }, token);
}

/** GET /sessions/{id} — own detail; the id segment is escaped (Plan 69 §D-A). */
export function loadSession(
  token: string,
  sessionId: string,
): Promise<SessionDetailView> {
  return requestJson<SessionDetailView>(
    `/sessions/${encodeURIComponent(sessionId)}`,
    { method: "GET" },
    token,
  );
}

/** PATCH /sessions/{id} — set the star flag; returns the updated summary (Plan 80 §B.7.8). */
export function setSessionStarred(
  token: string,
  sessionId: string,
  starred: boolean,
): Promise<SessionSummaryView> {
  return requestJson<SessionSummaryView>(
    `/sessions/${encodeURIComponent(sessionId)}`,
    { method: "PATCH", body: JSON.stringify({ starred }) },
    token,
  );
}

/**
 * GET /traces — own traces from the token sub (Plan 69 §D-D); when a
 * non-blank sessionId is given, filter to that session server-side.
 * Omitted/blank sessionId keeps the legacy unfiltered own-scope read.
 * Returns the admin-traces response shape; scope is server-derived.
 */
export function loadOwnTraces(
  token: string,
  sessionId?: string | null,
): Promise<AdminTracesResponse> {
  const path =
    typeof sessionId === "string" && sessionId.trim() !== ""
      ? `/traces?session_id=${encodeURIComponent(sessionId)}`
      : "/traces";
  return requestJson<AdminTracesResponse>(path, { method: "GET" }, token);
}
