// apiClient encoding contract (Plan 64 §D6, node environment):
// loadAdminTraces percent-encodes the query via URLSearchParams,
// sends the bearer token with GET, and inherits the existing
// requestJson 422 fields mapping.

import {
  afterEach,
  describe,
  expect,
  it,
  vi,
} from "vitest";
import {
  ApiError,
  createChatTask,
  getChatTask,
  loadAdminTraces,
  loadOwnTraces,
  loadSession,
  loadSessions,
  setSessionStarred,
} from "./apiClient";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
  vi.unstubAllGlobals();
});

function jsonResponse(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// Shared fetch stub: captures the last request url/init and replies
// with the given payload/status (default 200).
function captureFetch(payload: unknown, status = 200) {
  const state = { url: "", init: undefined as RequestInit | undefined };
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      state.url = String(input);
      state.init = init;
      return jsonResponse(payload, status);
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return state;
}

describe("loadAdminTraces (Plan 64 §D3)", () => {
  it("encodes a hostile user_id and sends limit, GET and bearer", async () => {
    const hostile = "user with spaces & symbols = plus?x=1";
    const payload = {
      traces: [],
      count: 0,
      limit: 7,
      user_id: hostile,
    };
    let capturedUrl = "";
    let capturedInit: RequestInit | undefined;
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        capturedUrl = String(input);
        capturedInit = init;
        return jsonResponse(payload, 200);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await loadAdminTraces("tok-123", {
      user_id: hostile,
      limit: 7,
    });

    expect(result).toEqual(payload);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(capturedUrl.startsWith("/buyer-api/admin/traces?")).toBe(true);
    const params = new URLSearchParams(capturedUrl.split("?")[1] ?? "");
    expect(params.get("user_id")).toBe(hostile);
    expect(params.get("limit")).toBe("7");
    expect(capturedInit?.method).toBe("GET");
    const headers = capturedInit?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok-123");
  });

  it("maps a 422 body to ApiError(422) with fields via requestJson", async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse(
        {
          detail: [
            { loc: ["query", "user_id"], msg: "invalid", type: "value_error" },
            { loc: ["query", "limit"], msg: "invalid", type: "value_error" },
          ],
        },
        422,
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    let caught: unknown;
    try {
      await loadAdminTraces("tok-123", { user_id: "someone", limit: 7 });
    } catch (error) {
      caught = error;
    }
    expect(caught).toBeInstanceOf(ApiError);
    const apiError = caught as ApiError;
    expect(apiError.status).toBe(422);
    expect(apiError.fields).toEqual(["user_id", "limit"]);
  });
});

describe("session reads + own traces (Plan 69 §D-A/§D-D)", () => {
  it("loadSessions GETs /sessions with bearer and no query", async () => {
    const payload = { sessions: [], count: 0, limit: 100 };
    const state = captureFetch(payload);
    await expect(loadSessions("tok-123")).resolves.toEqual(payload);
    expect(state.url).toBe("/buyer-api/sessions");
    expect(state.init?.method).toBe("GET");
    const headers = state.init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok-123");
  });

  it("loadSession percent-encodes the session id segment", async () => {
    const payload = {
      session_id: "a/b c",
      title: "t",
      created_at: "2026-12-14T09:00:00+00:00",
      updated_at: "2026-12-14T10:00:00+00:00",
      agent_state: {},
      history: [],
    };
    const state = captureFetch(payload);
    await expect(loadSession("tok-123", "a/b c")).resolves.toEqual(payload);
    expect(state.url).toBe("/buyer-api/sessions/a%2Fb%20c");
    expect(state.init?.method).toBe("GET");
  });

  it("setSessionStarred PATCHes the escaped session url with JSON body and bearer", async () => {
    const payload = {
      session_id: "a/b c",
      title: "t",
      created_at: "2026-12-14T09:00:00+00:00",
      updated_at: "2026-12-14T10:00:00+00:00",
      starred: true,
    };
    const state = captureFetch(payload);
    await expect(
      setSessionStarred("tok-123", "a/b c", true),
    ).resolves.toEqual(payload);
    expect(state.url).toBe("/buyer-api/sessions/a%2Fb%20c");
    expect(state.init?.method).toBe("PATCH");
    expect(JSON.parse(String(state.init?.body))).toEqual({ starred: true });
    const headers = state.init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok-123");
    expect(headers["Content-Type"]).toBe("application/json");
  });

  it("loadOwnTraces GETs /traces with no query string", async () => {
    const payload = { traces: [], count: 0, limit: 20, user_id: "user-1" };
    const state = captureFetch(payload);
    await expect(loadOwnTraces("tok-123")).resolves.toEqual(payload);
    expect(state.url).toBe("/buyer-api/traces");
    expect(state.url).not.toContain("?");
    expect(state.init?.method).toBe("GET");
    const headers = state.init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok-123");
  });

  it("loadOwnTraces with a sessionId filters server-side by exact session", async () => {
    const payload = { traces: [], count: 0, limit: 20, user_id: "user-1" };
    const state = captureFetch(payload);
    await expect(loadOwnTraces("tok", "sess-1")).resolves.toEqual(payload);
    expect(state.url).toBe("/buyer-api/traces?session_id=sess-1");
    expect(state.init?.method).toBe("GET");
  });

  it("loadOwnTraces percent-encodes the session_id query value", async () => {
    const payload = { traces: [], count: 0, limit: 20, user_id: "user-1" };
    const state = captureFetch(payload);
    await expect(loadOwnTraces("tok", "a/b c?d=e")).resolves.toEqual(payload);
    expect(state.url).toBe("/buyer-api/traces?session_id=a%2Fb%20c%3Fd%3De");
  });

  it.each([null, "  ", ""])(
    "loadOwnTraces with sessionId %j keeps the unfiltered /traces path",
    async (sessionId) => {
      const payload = { traces: [], count: 0, limit: 20, user_id: "user-1" };
      const state = captureFetch(payload);
      await expect(loadOwnTraces("tok", sessionId)).resolves.toEqual(payload);
      expect(state.url).toBe("/buyer-api/traces");
      expect(state.url).not.toContain("?");
    },
  );
});

// Plan 63 §20 pin 2/10: async task create + poll client contract.
describe("async chat tasks (Plan 63 §20)", () => {
  it("createChatTask POSTs /chat/tasks with bearer and JSON body on 202", async () => {
    const payload = { task_id: "task-1", session_id: "sess-1", status: "queued" };
    const state = captureFetch(payload, 202);
    await expect(
      createChatTask("tok-123", { message: "quero um fone" }),
    ).resolves.toEqual(payload);
    expect(state.url).toBe("/buyer-api/chat/tasks");
    expect(state.init?.method).toBe("POST");
    expect(JSON.parse(String(state.init?.body))).toEqual({
      message: "quero um fone",
    });
    const headers = state.init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok-123");
  });

  it("getChatTask GETs /chat/tasks/{id} with the id percent-encoded", async () => {
    const payload = { task_id: "a/b c?d=e", session_id: "sess-1", task_status: "running" };
    const state = captureFetch(payload);
    await expect(getChatTask("tok-123", "a/b c?d=e")).resolves.toEqual(payload);
    expect(state.url).toBe("/buyer-api/chat/tasks/a%2Fb%20c%3Fd%3De");
    expect(state.init?.method).toBe("GET");
    const headers = state.init?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer tok-123");
  });

  it.each([401, 404])("maps a %s poll response to ApiError(%s)", async (status) => {
    captureFetch({ detail: "generic" }, status);
    let caught: unknown;
    try {
      await getChatTask("tok-123", "task-1");
    } catch (error) {
      caught = error;
    }
    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).status).toBe(status);
  });

  it("maps a 401 create response to ApiError(401)", async () => {
    captureFetch({ detail: "generic" }, 401);
    await expect(
      createChatTask("tok-123", { message: "oi" }),
    ).rejects.toMatchObject({ status: 401 });
  });
});
