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
  loadAdminTraces,
  loadOwnTraces,
  loadSession,
  loadSessions,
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
  function captureFetch(payload: unknown) {
    const state = { url: "", init: undefined as RequestInit | undefined };
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        state.url = String(input);
        state.init = init;
        return jsonResponse(payload, 200);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    return state;
  }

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
});
