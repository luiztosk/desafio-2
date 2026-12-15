// Plan 67 S5c (frame schema §14.1, pt-BR copy §14.2, query-token auth
// §13.2): the WS progress manager driven through a fake socket. Token
// values are sentinels: tests assert URL structure only (protocol,
// host, path, token-param presence) and never print or snapshot a
// token-bearing URL, and never assert a token value.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { WsProgressFrame } from "../types";
import {
  buildWsUrl,
  createChatProgressManager,
  parseProgressFrame,
} from "./chatProgressWs";
import type { WebSocketLike } from "./chatProgressWs";

const SENTINEL = "FAKE_TOKEN_SENTINEL_for_structure_only";
const WS_HOST = "tzzn4kz110.execute-api.us-east-1.amazonaws.com";
const WS_URL = `${WS_HOST}/prod`;

class FakeSocket implements WebSocketLike {
  readyState = 0;
  onopen: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  closeCalls = 0;

  constructor(readonly url: string) {}

  close(): void {
    this.closeCalls += 1;
    this.readyState = 3;
  }

  open(): void {
    this.readyState = 1;
    this.onopen?.(new Event("open"));
  }

  message(data: unknown): void {
    this.onmessage?.({ data } as MessageEvent);
  }

  failBeforeOpen(): void {
    this.readyState = 3;
    this.onerror?.(new Event("error"));
    this.onclose?.({} as CloseEvent);
  }

  dropAfterOpen(): void {
    this.readyState = 3;
    this.onclose?.({} as CloseEvent);
  }
}

let consoleSpies: ReturnType<typeof vi.spyOn>[] = [];

beforeEach(() => {
  vi.useFakeTimers();
  consoleSpies = ["log", "warn", "error", "info", "debug"].map((method) =>
    vi.spyOn(console, method as "log").mockImplementation(() => undefined),
  );
});

afterEach(() => {
  for (const spy of consoleSpies) {
    spy.mockRestore();
  }
  consoleSpies = [];
  vi.useRealTimers();
  vi.clearAllMocks();
});

async function flushMicrotasks(): Promise<void> {
  for (let i = 0; i < 10; i += 1) {
    await Promise.resolve();
  }
}

function frameJson(over: Partial<WsProgressFrame> = {}): string {
  return JSON.stringify({
    type: "progress",
    seq: 1,
    task_id: "task-1",
    tool: "shipping_quotes",
    phase: "start",
    message: "Consultando as opções de entrega...",
    ts: "2026-12-15T18:00:00+00:00",
    ...over,
  });
}

function makeManager(
  overrides: {
    wsUrl?: string | null;
    resolveToken?: () => Promise<string>;
  } = {},
) {
  const sockets: FakeSocket[] = [];
  const factory = vi.fn((url: string) => {
    const socket = new FakeSocket(url);
    sockets.push(socket);
    return socket;
  });
  const onProgress = vi.fn();
  let tokenSeq = 0;
  const resolveToken =
    overrides.resolveToken ??
    vi.fn(async () => {
      tokenSeq += 1;
      return tokenSeq === 1 ? SENTINEL : `${SENTINEL}_next_${tokenSeq}`;
    });
  const manager = createChatProgressManager({
    wsUrl: overrides.wsUrl === undefined ? WS_URL : overrides.wsUrl,
    resolveToken,
    onProgress,
    webSocketFactory: factory,
    reconnectBackoffMs: 1000,
  });
  return { manager, sockets, factory, onProgress, resolveToken };
}

async function connectAndOpen(h: ReturnType<typeof makeManager>) {
  h.manager.ensureConnected();
  await flushMicrotasks();
  expect(h.sockets).toHaveLength(1);
  h.sockets[0].open();
}

function expectWsUrlStructure(url: string) {
  const parsed = new URL(url);
  expect(parsed.protocol).toBe("wss:");
  expect(parsed.host).toBe(WS_HOST);
  expect(parsed.pathname).toBe("/prod");
  const tokenParam = parsed.searchParams.get("token");
  expect(typeof tokenParam).toBe("string");
  expect(tokenParam?.length).toBeGreaterThan(0);
}

describe("buildWsUrl", () => {
  it("prepends wss:// to the scheme-less deployed BuyerWsUrl host", () => {
    expectWsUrlStructure(buildWsUrl(WS_URL, SENTINEL));
  });

  it("preserves an existing wss:// scheme and strips trailing slashes", () => {
    const url = buildWsUrl(`wss://${WS_URL}///`, SENTINEL);
    expectWsUrlStructure(url);
    expect(new URL(url).pathname).toBe("/prod");
  });

  it("appends with & when a query string already exists", () => {
    const url = buildWsUrl("wss://example.invalid/prod?foo=bar", SENTINEL);
    const parsed = new URL(url);
    expect(parsed.searchParams.get("foo")).toBe("bar");
    expect(parsed.searchParams.get("token")?.length).toBeGreaterThan(0);
  });

  it("percent-encodes token characters that need encoding", () => {
    const url = buildWsUrl(WS_URL, "tok+en/with=sign&x");
    const queryPart = url.split("?")[1] ?? "";
    expect(queryPart).not.toContain("+");
    expect(queryPart).not.toContain("/");
    expect(queryPart).toContain("%2F");
    expect(new URL(url).searchParams.get("token")?.length).toBeGreaterThan(0);
  });

  it("trims surrounding whitespace from the base url", () => {
    expectWsUrlStructure(buildWsUrl(`  ${WS_URL}/  `, SENTINEL));
  });
});

describe("parseProgressFrame", () => {
  it("accepts a valid §14.1 frame verbatim", () => {
    expect(parseProgressFrame(frameJson())).toEqual({
      type: "progress",
      seq: 1,
      task_id: "task-1",
      tool: "shipping_quotes",
      phase: "start",
      message: "Consultando as opções de entrega...",
      ts: "2026-12-15T18:00:00+00:00",
    });
  });

  it("accepts an empty tool string (typeof string is the frozen rule)", () => {
    expect(parseProgressFrame(frameJson({ tool: "" }))?.tool).toBe("");
  });

  it.each([
    ["non-string number", 42],
    ["non-string null", null],
    ["non-string undefined", undefined],
    ["non-string object", { type: "progress" }],
    ["invalid JSON", "not-json{"],
    ["JSON array", "[1,2]"],
    ["wrong type", frameJson({ type: "chat" as never })],
    ["seq zero", frameJson({ seq: 0 })],
    ["seq fractional", frameJson({ seq: 1.5 })],
    ["seq string", frameJson({ seq: "1" as never })],
    ["empty task_id", frameJson({ task_id: "" })],
    ["missing task_id", JSON.stringify({ ...JSON.parse(frameJson()), task_id: undefined })],
    ["missing tool", JSON.stringify({ ...JSON.parse(frameJson()), tool: undefined })],
    ["bad phase", frameJson({ phase: "running" as never })],
    ["empty message", frameJson({ message: "" })],
    ["missing message", JSON.stringify({ ...JSON.parse(frameJson()), message: undefined })],
    ["non-string ts", frameJson({ ts: 42 as never })],
  ])("rejects %s", (_label, input) => {
    expect(parseProgressFrame(input)).toBeNull();
  });
});

describe("createChatProgressManager connection lifecycle", () => {
  it("is inert when wsUrl is null, empty, or whitespace (factory never called)", async () => {
    for (const wsUrl of [null, "", "   "] as const) {
      const h = makeManager({ wsUrl });
      h.manager.ensureConnected();
      await flushMicrotasks();
      await vi.advanceTimersByTimeAsync(10000);
      expect(h.factory).not.toHaveBeenCalled();
      expect(h.sockets).toHaveLength(0);
    }
  });

  it("creates no socket when the resolved token is empty or whitespace", async () => {
    const h = makeManager({ resolveToken: vi.fn(async () => "   ") });
    h.manager.ensureConnected();
    await flushMicrotasks();
    await vi.advanceTimersByTimeAsync(10000);
    expect(h.factory).not.toHaveBeenCalled();
  });

  it("creates no socket and no unhandled rejection when the resolver rejects", async () => {
    const h = makeManager({
      resolveToken: vi.fn(async () => {
        throw new Error("resolver unavailable");
      }),
    });
    h.manager.ensureConnected();
    await flushMicrotasks();
    await vi.advanceTimersByTimeAsync(10000);
    expect(h.factory).not.toHaveBeenCalled();
    expect(h.sockets).toHaveLength(0);
  });

  it("is a singleton: repeated ensureConnected while connecting/open creates exactly one socket", async () => {
    const h = makeManager();
    h.manager.ensureConnected();
    h.manager.ensureConnected();
    h.manager.ensureConnected();
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(1);
    expectWsUrlStructure(h.sockets[0].url);

    h.manager.ensureConnected();
    await flushMicrotasks();
    h.sockets[0].open();
    h.manager.ensureConnected();
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(1);
    expect(h.factory).toHaveBeenCalledTimes(1);
  });

  it("degrades silently when the first socket fails before open (no reconnect storm, no throw)", async () => {
    const h = makeManager();
    h.manager.ensureConnected();
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(1);

    h.sockets[0].failBeforeOpen();
    await vi.advanceTimersByTimeAsync(60000);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(1);
  });

  it("reconnects exactly once after a post-open drop, then degrades when that attempt fails before open", async () => {
    // Frozen rule: reconnectAttempted is set when scheduling and
    // cleared on successful onopen; a failure before open never
    // reschedules (the one-reconnect -> poll-only acceptance leg).
    const h = makeManager();
    await connectAndOpen(h);

    h.sockets[0].dropAfterOpen();
    await vi.advanceTimersByTimeAsync(999);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(1);

    await vi.advanceTimersByTimeAsync(1);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(2);
    expectWsUrlStructure(h.sockets[1].url);
    // The reconnect resolved a fresh token through the same resolver.
    expect(h.resolveToken).toHaveBeenCalledTimes(2);

    h.sockets[1].failBeforeOpen();
    await vi.advanceTimersByTimeAsync(10000);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(2);
  });

  it("resets the reconnect budget on a successful onopen (a later drop is a new episode)", async () => {
    const h = makeManager();
    await connectAndOpen(h);

    h.sockets[0].dropAfterOpen();
    await vi.advanceTimersByTimeAsync(1000);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(2);

    h.sockets[1].open();
    h.sockets[1].dropAfterOpen();
    await vi.advanceTimersByTimeAsync(999);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(2);

    await vi.advanceTimersByTimeAsync(1);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(3);
    h.manager.close();
  });

  it("intentional close suppresses reconnect, and ensureConnected after close starts fresh", async () => {
    const h = makeManager();
    await connectAndOpen(h);

    h.manager.close();
    expect(h.sockets[0].closeCalls).toBe(1);
    await vi.advanceTimersByTimeAsync(10000);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(1);

    h.manager.ensureConnected();
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(2);
    expectWsUrlStructure(h.sockets[1].url);
    h.manager.close();
  });

  it("close during a pending reconnect backoff cancels the pending attempt", async () => {
    const h = makeManager();
    await connectAndOpen(h);

    h.sockets[0].dropAfterOpen();
    await vi.advanceTimersByTimeAsync(500);
    h.manager.close();
    await vi.advanceTimersByTimeAsync(10000);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(1);

    h.manager.ensureConnected();
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(2);
    h.manager.close();
  });

  it("close is idempotent, including before any socket exists", async () => {
    const h = makeManager();
    h.manager.close();
    h.manager.close();
    await connectAndOpen(h);
    h.manager.close();
    h.manager.close();
    expect(h.sockets[0].closeCalls).toBe(1);
  });

  it("a token resolution completing after close() opens no socket (stale epoch)", async () => {
    let resolveLate!: (token: string) => void;
    const h = makeManager({
      resolveToken: vi.fn(
        () =>
          new Promise<string>((resolve) => {
            resolveLate = resolve;
          }),
      ),
    });
    h.manager.ensureConnected();
    h.manager.close();
    resolveLate(SENTINEL);
    await flushMicrotasks();
    await vi.advanceTimersByTimeAsync(10000);
    expect(h.factory).not.toHaveBeenCalled();
    expect(h.sockets).toHaveLength(0);
  });

  it("never logs the token on any console channel across connect, frames, drop, and close", async () => {
    const h = makeManager();
    await connectAndOpen(h);
    h.manager.setActiveTask("task-1");
    h.sockets[0].message(frameJson());
    h.sockets[0].dropAfterOpen();
    await vi.advanceTimersByTimeAsync(1000);
    await flushMicrotasks();
    expect(h.sockets).toHaveLength(2);
    h.sockets[1].failBeforeOpen();
    h.manager.close();

    const sawSentinel = consoleSpies.some((spy) =>
      spy.mock.calls.some((call) => {
        const serialized = call
          .map((arg) => {
            try {
              return JSON.stringify(arg) ?? String(arg);
            } catch {
              return String(arg);
            }
          })
          .join(" ");
        return serialized.includes(SENTINEL);
      }),
    );
    expect(sawSentinel).toBe(false);
  });
});

describe("createChatProgressManager frame delivery", () => {
  it("delivers accepted frames for the active task with the message verbatim (§14.2 pt-BR copy)", async () => {
    const h = makeManager();
    await connectAndOpen(h);
    h.manager.setActiveTask("task-1");

    h.sockets[0].message(frameJson({ seq: 1 }));
    expect(h.onProgress).toHaveBeenCalledTimes(1);
    expect(h.onProgress).toHaveBeenCalledWith({
      type: "progress",
      seq: 1,
      task_id: "task-1",
      tool: "shipping_quotes",
      phase: "start",
      message: "Consultando as opções de entrega...",
      ts: "2026-12-15T18:00:00+00:00",
    });

    h.sockets[0].message(
      frameJson({
        seq: 2,
        phase: "done",
        message: "Opções de entrega consultadas.",
      }),
    );
    expect(h.onProgress).toHaveBeenCalledTimes(2);
    expect(h.onProgress.mock.calls[1][0].message).toBe(
      "Opções de entrega consultadas.",
    );

    // Blocked phase (§14.2 shipping_quotes blocked copy): delivered
    // like start/done, message verbatim, at the next seq.
    h.sockets[0].message(
      frameJson({
        seq: 3,
        phase: "blocked",
        message: "Não foi possível consultar as opções de entrega.",
      }),
    );
    expect(h.onProgress).toHaveBeenCalledTimes(3);
    expect(h.onProgress).toHaveBeenLastCalledWith({
      type: "progress",
      seq: 3,
      task_id: "task-1",
      tool: "shipping_quotes",
      phase: "blocked",
      message: "Não foi possível consultar as opções de entrega.",
      ts: "2026-12-15T18:00:00+00:00",
    });
  });

  it("dedups per-task seq: replayed or older seq values are dropped", async () => {
    const h = makeManager();
    await connectAndOpen(h);
    h.manager.setActiveTask("task-1");

    h.sockets[0].message(frameJson({ seq: 2 }));
    h.sockets[0].message(frameJson({ seq: 2 }));
    h.sockets[0].message(frameJson({ seq: 1 }));
    expect(h.onProgress).toHaveBeenCalledTimes(1);

    h.sockets[0].message(frameJson({ seq: 3 }));
    expect(h.onProgress).toHaveBeenCalledTimes(2);
    expect(h.onProgress.mock.calls.map((call) => call[0].seq)).toEqual([2, 3]);
  });

  it("ignores frames before any setActiveTask and frames for a foreign task", async () => {
    const h = makeManager();
    await connectAndOpen(h);

    h.sockets[0].message(frameJson({ seq: 1 }));
    expect(h.onProgress).not.toHaveBeenCalled();

    h.manager.setActiveTask("task-1");
    h.sockets[0].message(frameJson({ seq: 1, task_id: "other-task" }));
    expect(h.onProgress).not.toHaveBeenCalled();

    h.sockets[0].message(frameJson({ seq: 1 }));
    expect(h.onProgress).toHaveBeenCalledTimes(1);

    h.manager.setActiveTask(null);
    h.sockets[0].message(frameJson({ seq: 2 }));
    expect(h.onProgress).toHaveBeenCalledTimes(1);
  });

  it("ignores malformed wire data without delivering or throwing", async () => {
    const h = makeManager();
    await connectAndOpen(h);
    h.manager.setActiveTask("task-1");

    h.sockets[0].message("not json");
    h.sockets[0].message(frameJson({ type: "chat" as never }));
    h.sockets[0].message(42);
    h.sockets[0].message(frameJson({ seq: 1 }));
    expect(h.onProgress).toHaveBeenCalledTimes(1);
  });
});
