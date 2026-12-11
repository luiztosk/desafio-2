// Buyer API client (Plan 30 §4): browser fetch only, the two §1 endpoints
// (POST /chat, PUT /settings), typed ApiError mapping per §1.4. Components
// never see raw Response objects. axios stays declared-but-unused (Plan 30 R4).

import type {
  ChatRequest,
  ChatResponse,
  SettingsPatch,
  SettingsPayload,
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

interface ImportMetaWithEnv {
  env?: Record<string, string | undefined>;
}

const meta = import.meta as unknown as ImportMetaWithEnv;

// §4 resolution: VITE_BUYER_API_BASE_URL verbatim if set, else same-origin
// "/buyer-api" (Vite proxy in dev/preview). Trailing slashes are stripped so
// "/chat" and "/settings" join cleanly; an empty value falls back to default.
const BASE_URL =
  (meta.env?.VITE_BUYER_API_BASE_URL ?? "/buyer-api").replace(/\/+$/, "") ||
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
