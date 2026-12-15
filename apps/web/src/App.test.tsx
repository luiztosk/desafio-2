// @vitest-environment jsdom
// App-level opened-panel contents + session restore (Plan 69 §D-E,
// Plan 80 FE-1 ACC-115 amended): sign-in hydrates server session
// stubs from GET /sessions, detail loads lazily on first select, and
// an account switch resets the local slate. The widget now opens the
// Sheet directly (no menu in between), headed by the static widget
// identity row with the sole Sair directly under it, and the panel
// carries no Traces section for any authenticated user. Settings load
// remains the entry call alongside the session list. The Amplify
// wrapper (lib/auth) is stubbed so importing App never touches
// aws-amplify.

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ChatTaskPollCompleted,
  SettingsPayload,
  SessionDetailView,
  SessionsResponse,
  ToolInfo,
  WsProgressFrame,
} from "./types";
import { installMessageScrollerTestStubs } from "./test/messageScrollerStubs";
import { readFileSync } from "node:fs";
import { join } from "node:path";

vi.mock("./apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./apiClient")>();
  return {
    ...actual,
    loadSettings: vi.fn(),
    loadTools: vi.fn(),
    saveSettings: vi.fn(),
    sendChatMessage: vi.fn(),
    createChatTask: vi.fn(),
    getChatTask: vi.fn(),
    loadAdminTraces: vi.fn(),
    loadOwnTraces: vi.fn(),
    loadSessions: vi.fn(),
    loadSession: vi.fn(),
    setSessionStarred: vi.fn(),
    createInvite: vi.fn(),
  };
});

vi.mock("./lib/auth", () => ({
  configureAuth: vi.fn(),
  fetchIdToken: vi.fn().mockResolvedValue(null),
  signInWithEmail: vi.fn(),
  confirmNewPassword: vi.fn(),
  signOutUser: vi.fn().mockResolvedValue(undefined),
}));

// Plan 67 S5c: the WS progress manager is faked so App wiring tests can
// record lifecycle calls and emit frames through the captured
// onProgress callback. The real manager is inert with wsUrl unset, so
// every pre-existing test in this file stays green under this fake.
const wsHarness = vi.hoisted(() => ({
  createCount: 0,
  ensureConnectedCount: 0,
  closeCount: 0,
  activeTaskIds: [] as Array<string | null>,
  onProgress: null as ((frame: WsProgressFrame) => void) | null,
}));

vi.mock("./lib/chatProgressWs", () => ({
  createChatProgressManager: vi.fn(
    (options: { onProgress: (frame: WsProgressFrame) => void }) => {
      wsHarness.createCount += 1;
      wsHarness.onProgress = options.onProgress;
      return {
        ensureConnected: vi.fn(() => {
          wsHarness.ensureConnectedCount += 1;
        }),
        close: vi.fn(() => {
          wsHarness.closeCount += 1;
        }),
        setActiveTask: vi.fn((taskId: string | null) => {
          wsHarness.activeTaskIds.push(taskId);
        }),
      };
    },
  ),
}));

installMessageScrollerTestStubs();

import App from "./App";
import { signOutUser } from "./lib/auth";
import {
  ApiError,
  createChatTask,
  getChatTask,
  loadOwnTraces,
  loadSession,
  loadSessions,
  loadSettings,
  loadTools,
  setSessionStarred,
} from "./apiClient";

const loadSettingsMock = vi.mocked(loadSettings);
const loadToolsMock = vi.mocked(loadTools);
const loadSessionsMock = vi.mocked(loadSessions);
const loadSessionMock = vi.mocked(loadSession);
const loadOwnTracesMock = vi.mocked(loadOwnTraces);
const createChatTaskMock = vi.mocked(createChatTask);
const getChatTaskMock = vi.mocked(getChatTask);
const signOutUserMock = vi.mocked(signOutUser);
const setSessionStarredMock = vi.mocked(setSessionStarred);

const ECHO: SettingsPayload = {
  postal_code: null,
  shipping_method: null,
  customer_profile: {},
  per_turn_spending_usdc: 0,
  disabled_tools: [],
};

const TOOL_CATALOG: ToolInfo[] = [
  { id: "get_checkout_context", kind: "free", price_usdc: null, enabled: true },
  { id: "commit_order", kind: "free", price_usdc: null, enabled: true },
  { id: "clear_product_lock", kind: "free", price_usdc: null, enabled: true },
  { id: "product_catalog", kind: "free", price_usdc: null, enabled: true },
  { id: "aggregator_coupons", kind: "paid", price_usdc: 0.01, enabled: true },
  { id: "store_applicable_coupons", kind: "paid", price_usdc: 0.03, enabled: true },
  { id: "shipping_quotes", kind: "paid", price_usdc: 0.02, enabled: true },
];

const EMPTY_DETAIL: SessionDetailView = {
  session_id: "sess-1",
  title: "quero um fone",
  created_at: "2026-12-14T09:00:00+00:00",
  updated_at: "2026-12-14T10:00:00+00:00",
  agent_state: {},
  history: [],
};

function detailWithAssistant(
  sessionId: string,
  assistantText: string,
): SessionDetailView {
  return {
    session_id: sessionId,
    title: "quero um fone",
    created_at: "2026-12-14T09:00:00+00:00",
    updated_at: "2026-12-14T10:00:00+00:00",
    agent_state: {},
    history: [
      { role: "user", content: "quero um fone" },
      {
        role: "assistant",
        content: assistantText,
        status: "completed",
        clarification: null,
        task_id: "task-9",
        commits: [
          { store: "TiendaLibre", product_id: "prod-1", coupon_code: "PRIMEIRA30" },
        ],
        blocked: [],
      },
    ],
  };
}

function base64url(text: string): string {
  return btoa(text)
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function makeToken(payload: unknown): string {
  const header = base64url(JSON.stringify({ alg: "none", typ: "JWT" }));
  const body = base64url(JSON.stringify(payload));
  return `${header}.${body}.test-signature`;
}

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  vi.clearAllMocks();
  signOutUserMock.mockResolvedValue(undefined);
  loadSettingsMock.mockResolvedValue(ECHO);
  loadToolsMock.mockResolvedValue(TOOL_CATALOG);
  loadSessionsMock.mockResolvedValue({ sessions: [], count: 0, limit: 100 });
  loadSessionMock.mockResolvedValue(EMPTY_DETAIL);
  setSessionStarredMock.mockResolvedValue({
    session_id: "sess-1",
    title: "quero um fone",
    created_at: "2026-12-14T09:00:00+00:00",
    updated_at: "2026-12-14T10:00:00+00:00",
    starred: true,
  });
  createChatTaskMock.mockResolvedValue({
    task_id: "task-1",
    session_id: "sess-1",
    status: "queued",
  });
  getChatTaskMock.mockResolvedValue({
    task_id: "task-1",
    session_id: "sess-1",
    status: "completed",
    outcome: {
      text: "Resposta do agente.",
      clarification: null,
      commits: [],
      blocked: [],
    },
    task_status: "completed",
  });
});

async function submitDevToken(token: string) {
  const input = await screen.findByLabelText(
    "Token de desenvolvimento (somente local)",
  );
  fireEvent.change(input, { target: { value: token } });
  fireEvent.click(
    screen.getByRole("button", {
      name: "Usar token de desenvolvimento",
    }),
  );
  // Authenticated shell mounted: the settings load was issued.
  await waitFor(() => {
    expect(loadSettingsMock).toHaveBeenCalled();
  });
}

async function enterDevToken(token: string) {
  render(<App />);
  await submitDevToken(token);
}

// Plan 80 FE-1 (ACC-115 amended): activating the header widget opens
// the Sheet directly — no menu appears between widget and panel.
// jsdom-verified driving: a plain click on the widget trigger opens
// the Radix dialog (see ui-primitives Sheet probe), and Escape on the
// dialog closes the Sheet. The trigger is located by role/name, not
// by #user-widget-toggle (Radix Slot does not surface that id on the
// cloned trigger in every environment).
async function openSheetViaWidget(): Promise<HTMLElement> {
  const trigger = screen.getByRole("button", { name: /Sessão ativa|@/ });
  fireEvent.click(trigger);
  return screen.findByRole("dialog");
}

async function closeSheetWithEscape() {
  fireEvent.keyDown(await screen.findByRole("dialog"), { key: "Escape" });
  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
}

describe("App opened-panel contents (Plan 80 FE-1, ACC-115 amended)", () => {
  it.each([
    ["admins claims", makeToken({ sub: "admin-sub", "cognito:groups": ["Admins"] })],
    ["non-admin groups", makeToken({ sub: "user-sub", "cognito:groups": ["Users"] })],
    ["no groups", makeToken({ sub: "user-sub" })],
    ["opaque token", "opaque-dev-token-value"],
  ])("shows no Traces section in the opened panel for %s", async (_label, token) => {
    await enterDevToken(token);
    // Widget-headed direct open (Plan 80 §B.4/§B.5, coordinator D2):
    // no Traces section exists inside the panel for any token, and
    // the traces hook no longer fetches in the background.
    const dialog = await openSheetViaWidget();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(within(dialog).queryByText("Traces")).toBeNull();
    expect(document.getElementById("panel-traces")).toBeNull();
    expect(document.getElementById("panel-traces-toggle")).toBeNull();
    expect(loadOwnTracesMock).not.toHaveBeenCalled();
    // The settings section is present and reachable by role.
    expect(
      within(dialog).getByRole("button", { name: "Configurações" }),
    ).toBeTruthy();
  });
});

describe("App session restore (Plan 69 §D-E)", () => {
  it("auto-opens the newest stub on sign-in and keeps older stubs lazy", async () => {
    const token = makeToken({ sub: "user-sub" });
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-newest-long-id",
          title: "primeira conversa recente",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
        {
          session_id: "sess-older-long-id",
          title: "segunda conversa antiga",
          created_at: "2026-12-14T08:00:00+00:00",
          updated_at: "2026-12-14T09:00:00+00:00",
        },
      ],
      count: 2,
      limit: 100,
    });
    loadSessionMock.mockResolvedValue(
      detailWithAssistant("sess-newest-long-id", "Aqui está."),
    );
    await enterDevToken(token);
    expect(loadSessionsMock).toHaveBeenCalledWith(token);
    // Untouched placeholder dropped; newest stub is active with no click.
    expect(screen.queryByText("Sem mensagens ainda")).toBeNull();
    const newestButton = await screen.findByRole("button", {
      name: /primeira conversa recente/,
    });
    expect(newestButton.getAttribute("aria-current")).toBe("true");
    expect(
      screen.getByRole("button", { name: /segunda conversa antiga/ }),
    ).toBeTruthy();
    // Auto-opened history renders, commit chip included.
    expect(await screen.findByText("Aqui está.")).toBeTruthy();
    expect(screen.getByText("Loja: TiendaLibre")).toBeTruthy();
    // Chat-id row shows the (truncated) newest session id.
    expect(screen.getByText("ID da conversa")).toBeTruthy();
    expect(
      document.querySelector(".conversation-session-id")?.textContent,
    ).toBe("sess-new");
    // Exactly one detail fetch (newest, just-signed-in token); the
    // older stub stays lazy and nothing is sent.
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
    expect(loadSessionMock).toHaveBeenCalledWith(
      token,
      "sess-newest-long-id",
    );
    expect(loadSessionMock).not.toHaveBeenCalledWith(
      expect.anything(),
      "sess-older-long-id",
    );
    expect(createChatTaskMock).not.toHaveBeenCalled();
  });

  it("renders a stored product-name title in the session list (A2-17)", async () => {
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-prod",
          title: "Fone XYZ",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    await enterDevToken(makeToken({ sub: "user-sub" }));
    expect(
      await screen.findByRole("button", { name: /Fone XYZ/ }),
    ).toBeTruthy();
  });

  it("loads an older stub detail lazily on first select and never refetches", async () => {
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-newest-long-id",
          title: "conversa mais recente",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
        {
          session_id: "sess-older-long-id",
          title: "quero um fone",
          created_at: "2026-12-14T08:00:00+00:00",
          updated_at: "2026-12-14T09:00:00+00:00",
        },
      ],
      count: 2,
      limit: 100,
    });
    loadSessionMock.mockImplementation(async (_token, sessionId) =>
      sessionId === "sess-newest-long-id"
        ? detailWithAssistant(
            "sess-newest-long-id",
            "Resposta mais recente.",
          )
        : detailWithAssistant("sess-older-long-id", "Aqui está."),
    );
    const token = makeToken({ sub: "user-sub" });
    await enterDevToken(token);
    // Auto-open fetched only the newest stub so far.
    expect(await screen.findByText("Resposta mais recente.")).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
    expect(loadSessionMock).toHaveBeenCalledWith(
      token,
      "sess-newest-long-id",
    );

    const olderButton = await screen.findByRole("button", {
      name: /quero um fone/,
    });
    fireEvent.click(olderButton);
    expect(await screen.findByText("Aqui está.")).toBeTruthy();
    expect(screen.getByText("Loja: TiendaLibre")).toBeTruthy();
    expect(screen.queryByText("Resposta mais recente.")).toBeNull();
    expect(
      document.querySelector(".conversation-session-id")?.textContent,
    ).toBe("sess-old");
    expect(loadSessionMock).toHaveBeenCalledTimes(2);
    expect(loadSessionMock).toHaveBeenCalledWith(
      token,
      "sess-older-long-id",
    );

    // Re-clicking hydrated stubs (older, then back to newest) never
    // refetches.
    fireEvent.click(olderButton);
    const newestButton = await screen.findByRole("button", {
      name: /conversa mais recente/,
    });
    fireEvent.click(newestButton);
    expect(await screen.findByText("Resposta mais recente.")).toBeTruthy();
    await waitFor(() => {
      expect(loadSessionMock).toHaveBeenCalledTimes(2);
    });
  });

  it("marks auto-opened detail 403 closed without refetching on reselect", async () => {
    const token = makeToken({ sub: "user-sub" });
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-newest-long-id",
          title: "quero um fone",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    loadSessionMock.mockRejectedValue(new ApiError(403));
    await enterDevToken(token);
    // No click: auto-open itself surfaced the 403.
    expect(
      await screen.findByText("Esta conversa não está acessível."),
    ).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
    expect(loadSessionMock).toHaveBeenCalledWith(
      token,
      "sess-newest-long-id",
    );
    const closedButton = await screen.findByRole("button", {
      name: /quero um fone \(encerrada\)/,
    });
    fireEvent.click(closedButton);
    await waitFor(() => {
      expect(loadSessionMock).toHaveBeenCalledTimes(1);
    });
  });

  it("marks auto-opened detail 404 closed without refetching on reselect", async () => {
    const token = makeToken({ sub: "user-sub" });
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-newest-long-id",
          title: "quero um fone",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    loadSessionMock.mockRejectedValue(new ApiError(404));
    await enterDevToken(token);
    expect(
      await screen.findByText("Conversa não encontrada."),
    ).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
    expect(loadSessionMock).toHaveBeenCalledWith(
      token,
      "sess-newest-long-id",
    );
    const closedButton = await screen.findByRole("button", {
      name: /quero um fone \(encerrada\)/,
    });
    fireEvent.click(closedButton);
    await waitFor(() => {
      expect(loadSessionMock).toHaveBeenCalledTimes(1);
    });
  });

  it("retries a transiently failed auto-open on click of the active stub", async () => {
    const token = makeToken({ sub: "user-sub" });
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-newest-long-id",
          title: "quero um fone",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    loadSessionMock
      .mockRejectedValueOnce(new ApiError(500))
      .mockResolvedValueOnce(
        detailWithAssistant("sess-newest-long-id", "Aqui está."),
      );
    await enterDevToken(token);
    // Auto-open failed transiently: generic banner, stub stays
    // unhydrated (not closed) and active.
    expect(
      await screen.findByText("Algo deu errado. Tente novamente."),
    ).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
    const activeStub = await screen.findByRole("button", {
      name: /quero um fone/,
    });
    expect(activeStub.getAttribute("aria-current")).toBe("true");
    expect(
      screen.queryByRole("button", { name: /\(encerrada\)/ }),
    ).toBeNull();

    // Clicking the already-active stub retries the detail load.
    fireEvent.click(activeStub);
    expect(await screen.findByText("Aqui está.")).toBeTruthy();
    expect(screen.getByText("Loja: TiendaLibre")).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(2);
    expect(loadSessionMock).toHaveBeenCalledWith(
      token,
      "sess-newest-long-id",
    );
  });

  it("keeps the placeholder active with welcome and no detail fetch on an empty account", async () => {
    loadSessionsMock.mockResolvedValue({ sessions: [], count: 0, limit: 100 });
    await enterDevToken(makeToken({ sub: "user-sub" }));
    const placeholderButton = await screen.findByRole("button", {
      name: /Sem mensagens ainda/,
    });
    expect(placeholderButton.getAttribute("aria-current")).toBe("true");
    expect(
      await screen.findByText("Olá! Envie uma mensagem para começar."),
    ).toBeTruthy();
    expect(screen.queryByText("ID da conversa")).toBeNull();
    expect(loadSessionMock).not.toHaveBeenCalled();
  });

  it("activates a fresh welcome conversation on Nova conversa after hydrate", async () => {
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-newest-long-id",
          title: "quero um fone",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
        {
          session_id: "sess-older-long-id",
          title: "conversa antiga",
          created_at: "2026-12-14T08:00:00+00:00",
          updated_at: "2026-12-14T09:00:00+00:00",
        },
      ],
      count: 2,
      limit: 100,
    });
    loadSessionMock.mockResolvedValue(
      detailWithAssistant("sess-newest-long-id", "Aqui está."),
    );
    await enterDevToken(makeToken({ sub: "user-sub" }));
    expect(await screen.findByText("Aqui está.")).toBeTruthy();
    expect(screen.getByText("ID da conversa")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Nova conversa" }));
    const freshButton = await screen.findByRole("button", {
      name: /Sem mensagens ainda/,
    });
    expect(freshButton.getAttribute("aria-current")).toBe("true");
    expect(
      await screen.findByText("Olá! Envie uma mensagem para começar."),
    ).toBeTruthy();
    expect(screen.queryByText("ID da conversa")).toBeNull();
    // The fresh conversation prepends at the top; the hydrated stubs
    // keep their original relative order below it.
    const items = document.querySelectorAll(".conversation-item");
    expect(items).toHaveLength(3);
    expect(items[0].getAttribute("aria-current")).toBe("true");
    expect(items[0].textContent).toContain("Sem mensagens ainda");
    expect(items[1].textContent).toContain("quero um fone");
    expect(items[2].textContent).toContain("conversa antiga");
    // Selecting the previously-newest item still switches to it.
    fireEvent.click(items[1] as HTMLElement);
    expect(await screen.findByText("Aqui está.")).toBeTruthy();
    expect(items[1].getAttribute("aria-current")).toBe("true");
  });

  it("expires the session when the list load returns 401", async () => {
    loadSessionsMock.mockRejectedValue(new ApiError(401));
    await enterDevToken(makeToken({ sub: "user-sub" }));
    expect(
      await screen.findByText("Sua sessão expirou. Entre novamente."),
    ).toBeTruthy();
    expect(
      await screen.findByLabelText("Token de desenvolvimento (somente local)"),
    ).toBeTruthy();
  });

  it("resets conversations and refetches the list on account switch", async () => {
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-a",
          title: "conversa da conta A",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    render(<App />);
    await submitDevToken(makeToken({ sub: "user-a" }));
    expect(
      await screen.findByRole("button", { name: /conversa da conta A/ }),
    ).toBeTruthy();

    // Plan 80 FE-1: sign-out is the sole Sair button in the directly
    // opened Sheet, directly under the widget identity header.
    const dialog = await openSheetViaWidget();
    fireEvent.click(within(dialog).getByRole("button", { name: "Sair" }));
    await screen.findByLabelText("Token de desenvolvimento (somente local)");

    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-b",
          title: "conversa da conta B",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    vi.clearAllMocks();
    loadSettingsMock.mockResolvedValue(ECHO);
  loadToolsMock.mockResolvedValue(TOOL_CATALOG);
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-b",
          title: "conversa da conta B",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    loadSessionMock.mockResolvedValue(EMPTY_DETAIL);
    await submitDevToken(makeToken({ sub: "user-b" }));
    expect(
      await screen.findByRole("button", { name: /conversa da conta B/ }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: /conversa da conta A/ }),
    ).toBeNull();
    expect(loadSessionsMock).toHaveBeenCalledTimes(1);
  });

  it("keeps a placeholder the user already sent from and appends stubs without auto-open", async () => {
    // Deferred list: the user sends from the fresh placeholder before
    // the server list lands (used-placeholder race).
    let resolveList!: (value: SessionsResponse) => void;
    loadSessionsMock.mockImplementation(
      () =>
        new Promise<SessionsResponse>((resolve) => {
          resolveList = resolve;
        }),
    );
    createChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-local-new-id",
      status: "queued",
    });
    await enterDevToken(makeToken({ sub: "user-sub" }));

    fireEvent.change(screen.getByLabelText("Mensagem"), {
      target: { value: "quero um fone" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
    // The send landed on the placeholder (session id assigned) before
    // the list resolves.
    await waitFor(() => {
      expect(
        document.querySelector(".conversation-session-id")?.textContent,
      ).toBe("sess-loc");
    });

    await act(async () => {
      resolveList({
        sessions: [
          {
            session_id: "sess-newest-long-id",
            title: "conversa do servidor",
            created_at: "2026-12-14T09:00:00+00:00",
            updated_at: "2026-12-14T10:00:00+00:00",
          },
          {
            session_id: "sess-older-long-id",
            title: "conversa antiga do servidor",
            created_at: "2026-12-14T08:00:00+00:00",
            updated_at: "2026-12-14T09:00:00+00:00",
          },
        ],
        count: 2,
        limit: 100,
      });
    });

    // Placeholder kept and still active with its turn; stubs appended
    // after it and no auto-open detail fetch fired.
    const keptButton = await screen.findByRole("button", {
      name: /quero um fone/,
    });
    expect(keptButton.getAttribute("aria-current")).toBe("true");
    expect(screen.getAllByText("quero um fone").length).toBeGreaterThan(0);
    expect(
      await screen.findByRole("button", { name: /conversa do servidor/ }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /conversa antiga do servidor/ }),
    ).toBeTruthy();
    expect(loadSessionMock).not.toHaveBeenCalledWith(
      expect.anything(),
      "sess-newest-long-id",
    );
    expect(loadSessionMock).not.toHaveBeenCalled();
  });

  it("keeps a placeholder with a pending first turn and does not auto-open on hydrate", async () => {
    // Deferred list AND deferred create: the user has sent from the
    // fresh placeholder (user turn already appended) but the server
    // has not assigned a session id yet when the list lands. The
    // placeholder counts as used (turns > 0) even though its
    // sessionId is still null, so it must be kept (pending turn not
    // dropped) and no auto-open may fire.
    let resolveList!: (value: SessionsResponse) => void;
    loadSessionsMock.mockImplementation(
      () =>
        new Promise<SessionsResponse>((resolve) => {
          resolveList = resolve;
        }),
    );
    let resolveCreate!: (
      value: Awaited<ReturnType<typeof createChatTask>>,
    ) => void;
    createChatTaskMock.mockImplementation(
      () =>
        new Promise<Awaited<ReturnType<typeof createChatTask>>>((resolve) => {
          resolveCreate = resolve;
        }),
    );
    await enterDevToken(makeToken({ sub: "user-sub" }));

    fireEvent.change(screen.getByLabelText("Mensagem"), {
      target: { value: "quero um fone" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
    // Pending user turn rendered on the placeholder, no session id yet.
    expect(await screen.findByText("quero um fone")).toBeTruthy();

    await act(async () => {
      resolveList({
        sessions: [
          {
            session_id: "sess-newest-long-id",
            title: "conversa do servidor",
            created_at: "2026-12-14T09:00:00+00:00",
            updated_at: "2026-12-14T10:00:00+00:00",
          },
        ],
        count: 1,
        limit: 100,
      });
    });

    // Placeholder kept and still active with its pending turn; the
    // stub appended after it and no auto-open detail fetch fired.
    const keptButton = await screen.findByRole("button", {
      name: /Sem mensagens ainda/,
    });
    expect(keptButton.getAttribute("aria-current")).toBe("true");
    expect(screen.getAllByText("quero um fone").length).toBeGreaterThan(0);
    expect(
      await screen.findByRole("button", { name: /conversa do servidor/ }),
    ).toBeTruthy();
    expect(loadSessionMock).not.toHaveBeenCalled();

    // Let the pending send settle so no poll leaks past the test.
    await act(async () => {
      resolveCreate({
        task_id: "task-1",
        session_id: "sess-local-new-id",
        status: "queued",
      });
    });
  });

  it("does not refetch a closed (403) stub on reselect once pending fetches drain", async () => {
    const token = makeToken({ sub: "user-sub" });
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-newest-long-id",
          title: "quero um fone",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    loadSessionMock.mockRejectedValue(new ApiError(403));
    await enterDevToken(token);
    // Auto-open itself surfaced the 403 and closed the stub hydrated.
    expect(
      await screen.findByText("Esta conversa não está acessível."),
    ).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(1);

    const closedButton = await screen.findByRole("button", {
      name: /quero um fone \(encerrada\)/,
    });
    fireEvent.click(closedButton);
    // Drain queued microtasks/macrotasks so any refetch issued from
    // the async loader continuation has actually run before the
    // call count is asserted.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
  });

  it("does not duplicate the in-flight auto-open fetch when the active stub is clicked", async () => {
    const token = makeToken({ sub: "user-sub" });
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-newest-long-id",
          title: "quero um fone",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    let resolveDetail!: (value: SessionDetailView) => void;
    loadSessionMock.mockImplementation(
      () =>
        new Promise<SessionDetailView>((resolve) => {
          resolveDetail = resolve;
        }),
    );
    await enterDevToken(token);
    const activeButton = await screen.findByRole("button", {
      name: /quero um fone/,
    });
    await waitFor(() => {
      expect(loadSessionMock).toHaveBeenCalledTimes(1);
    });
    expect(loadSessionMock).toHaveBeenCalledWith(
      token,
      "sess-newest-long-id",
    );

    // Auto-open still pending: clicking the already-active stub must
    // not issue a second detail fetch for the same conversation.
    fireEvent.click(activeButton);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(loadSessionMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveDetail(
        detailWithAssistant("sess-newest-long-id", "Aqui está."),
      );
    });
    expect(await screen.findByText("Aqui está.")).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
  });

  it("activates the newest stub after hydrate when a conversation was opened before the list landed", async () => {
    // Deferred list: the user opens a fresh conversation before the
    // server list lands, so the slate at merge time is
    // [placeholder, userOpened]. The untouched placeholder is dropped
    // and the newest stub (not userOpened at index 0) must become
    // the active conversation via the auto-activation.
    let resolveList!: (value: SessionsResponse) => void;
    loadSessionsMock.mockImplementation(
      () =>
        new Promise<SessionsResponse>((resolve) => {
          resolveList = resolve;
        }),
    );
    const token = makeToken({ sub: "user-sub" });
    loadSessionMock.mockResolvedValue(
      detailWithAssistant("sess-newest-long-id", "Aqui está."),
    );
    await enterDevToken(token);

    fireEvent.click(screen.getByRole("button", { name: "Nova conversa" }));

    await act(async () => {
      resolveList({
        sessions: [
          {
            session_id: "sess-newest-long-id",
            title: "quero um fone",
            created_at: "2026-12-14T09:00:00+00:00",
            updated_at: "2026-12-14T10:00:00+00:00",
          },
        ],
        count: 1,
        limit: 100,
      });
    });

    const newestButton = await screen.findByRole("button", {
      name: /quero um fone/,
    });
    expect(newestButton.getAttribute("aria-current")).toBe("true");
    expect(await screen.findByText("Aqui está.")).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
    expect(loadSessionMock).toHaveBeenCalledWith(
      token,
      "sess-newest-long-id",
    );
    // The user-opened welcome conversation survived the merge but
    // is not the active one.
    expect(
      screen
        .getByRole("button", { name: /Sem mensagens ainda/ })
        .getAttribute("aria-current"),
    ).toBeNull();
  });

  it("discards a stale auto-open detail resolving after an account switch", async () => {
    const tokenA = makeToken({ sub: "user-a" });
    const tokenB = makeToken({ sub: "user-b" });
    let resolveDetailA!: (value: SessionDetailView) => void;
    loadSessionsMock.mockResolvedValueOnce({
      sessions: [
        {
          session_id: "sess-a-long-id",
          title: "conversa da conta A",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    loadSessionMock.mockImplementationOnce(
      () =>
        new Promise<SessionDetailView>((resolve) => {
          resolveDetailA = resolve;
        }),
    );
    render(<App />);
    await submitDevToken(tokenA);
    expect(
      await screen.findByRole("button", { name: /conversa da conta A/ }),
    ).toBeTruthy();
    // Auto-open for account A is in flight (deferred detail).
    await waitFor(() => {
      expect(loadSessionMock).toHaveBeenCalledTimes(1);
    });
    expect(loadSessionMock).toHaveBeenCalledWith(tokenA, "sess-a-long-id");

    const signOutDialog = await openSheetViaWidget();
    fireEvent.click(
      within(signOutDialog).getByRole("button", { name: "Sair" }),
    );
    await screen.findByLabelText("Token de desenvolvimento (somente local)");

    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-b-long-id",
          title: "conversa da conta B",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
    loadSessionMock.mockResolvedValue(
      detailWithAssistant("sess-b-long-id", "História da conta B."),
    );
    await submitDevToken(tokenB);
    expect(await screen.findByText("História da conta B.")).toBeTruthy();

    // The deferred account-A detail now resolves late: its epoch is
    // stale, so its turns must never land on account B's slate.
    await act(async () => {
      resolveDetailA(
        detailWithAssistant("sess-a-long-id", "História vazada da conta A."),
      );
    });
    expect(screen.queryByText("História vazada da conta A.")).toBeNull();
    expect(screen.getByText("História da conta B.")).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: /conversa da conta A/ }),
    ).toBeNull();
  });
});

// Plan 80 FE-1 (ACC-115 amended, coordinator D2/D5): the widget is
// the Sheet trigger — activating it opens the panel directly, headed
// by the static widget identity row, with the sole Sair directly
// under the header and no Traces section inside. Sole-sign-out law
// relocated, never duplicated: 0 "Sair" in the DOM while the Sheet is
// closed (Sheet unmounts its content), exactly one Sair button in
// the opened panel. State-persistence law unchanged: settings and
// invite drafts live in hooks above the Sheet and survive
// close/reopen via the widget without refetch.
describe("App direct Sheet open (Plan 80 FE-1, ACC-115 amended)", () => {
  const ADMIN_TOKEN = () =>
    makeToken({
      sub: "admin-sub",
      email: "root@example.com",
      "cognito:groups": ["Admins"],
    });

  it("holds the sole Sair directly under the widget header in the directly opened panel and signs out once", async () => {
    await enterDevToken(ADMIN_TOKEN());

    // Closed: no Sair anywhere in the DOM, no dialog, no menu, no
    // inline panel residue.
    expect(screen.queryByText("Sair")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.getElementById("side-panel")).toBeNull();
    const trigger = screen.getByRole("button", { name: /root@example\.com/ });
    expect(trigger.getAttribute("aria-haspopup")).toBe("dialog");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");

    // Direct open: one click on the widget, dialog immediately, and
    // no menu appears between widget and panel at any point.
    fireEvent.click(trigger);
    const dialog = await screen.findByRole("dialog");
    expect(screen.queryByRole("menu")).toBeNull();
    expect(trigger.getAttribute("aria-expanded")).toBe("true");

    // Topmost element: the static widget identity header row.
    const headerRow = dialog.querySelector(".user-widget-static");
    expect(headerRow).toBeTruthy();
    expect(headerRow?.tagName).toBe("DIV");
    expect(dialog.firstElementChild).toBe(headerRow);
    expect(
      headerRow?.querySelector(".user-widget-avatar")?.textContent,
    ).toBe("R");
    expect(
      within(headerRow as HTMLElement).getByText("root@example.com"),
    ).toBeTruthy();
    expect(
      within(headerRow as HTMLElement).getByText("Administrador"),
    ).toBeTruthy();
    // Static header carries no trigger semantics of its own.
    expect(dialog.querySelector("#user-widget-toggle")).toBeNull();
    expect(headerRow?.querySelector(".user-widget-chevron")).toBeNull();

    // Exactly one Sair in the opened panel, directly under the
    // header and before the first section.
    expect(screen.getAllByRole("button", { name: "Sair" })).toHaveLength(1);
    const sair = within(dialog).getByRole("button", { name: "Sair" });
    expect(sair.getAttribute("type")).toBe("button");
    // Sole vendored Button pin (mutation hardening): a plain
    // <button> swap would keep role/type/onClick but lose the
    // vendored component contract.
    expect(sair.getAttribute("data-slot")).toBe("button");
    const settingsToggle = within(dialog).getByRole("button", {
      name: "Configurações",
    });
    expect(
      (headerRow as HTMLElement).compareDocumentPosition(sair) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      sair.compareDocumentPosition(settingsToggle) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();

    // Escape closes the Sheet; Sair leaves the DOM with it (0).
    await closeSheetWithEscape();
    expect(screen.queryByText("Sair")).toBeNull();
    expect(trigger.getAttribute("aria-expanded")).toBe("false");

    // Reopen via the widget and sign out through the sole Sair.
    const reopened = await openSheetViaWidget();
    fireEvent.click(within(reopened).getByRole("button", { name: "Sair" }));
    await screen.findByLabelText("Token de desenvolvimento (somente local)");
    expect(signOutUserMock).toHaveBeenCalledTimes(1);
  });

  it("shows the Sessão ativa fallback, no badge, and no invite section for claimless non-admins", async () => {
    await enterDevToken(makeToken({ sub: "user-sub" }));
    const dialog = await openSheetViaWidget();
    expect(screen.queryByRole("menu")).toBeNull();
    // Static header row carries the fallback identity.
    const headerRow = dialog.querySelector(".user-widget-static");
    expect(headerRow).toBeTruthy();
    expect(
      within(headerRow as HTMLElement).getByText("Sessão ativa"),
    ).toBeTruthy();
    expect(
      headerRow?.querySelector(".user-widget-avatar")?.textContent,
    ).toBe("?");
    expect(within(dialog).queryByText("Administrador")).toBeNull();
    // Invites stay admin-only; Traces does not exist in the panel.
    expect(document.getElementById("panel-invites-toggle")).toBeNull();
    expect(
      within(dialog).queryByRole("button", { name: "Convidar usuário" }),
    ).toBeNull();
    expect(
      within(dialog).getByRole("button", { name: "Configurações" }),
    ).toBeTruthy();
    expect(within(dialog).queryByText("Traces")).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Sair" })).toBeTruthy();
  });

  it("ACC-115: unsaved settings draft survives Sheet close/reopen via widget without refetch", async () => {
    await enterDevToken(makeToken({ sub: "user-sub" }));

    const dialog = await openSheetViaWidget();
    // Widget-headed direct open: static identity row first, no menu.
    expect(screen.queryByRole("menu")).toBeNull();
    expect(dialog.querySelector(".user-widget-static")).toBeTruthy();
    // Overlay presentation: modal dialog (role=dialog) over the vendored
    // sheet overlay. (jsdom Radix does not surface aria-modal; the
    // overlay slot is the honest DOM pin.) The Radix a11y title is
    // screen-reader only — no visible "Painel" header, no SheetHeader.
    expect(document.querySelector('[data-slot="sheet-overlay"]')).not.toBeNull();
    expect(dialog.querySelector('[data-slot="sheet-header"]')).toBeNull();
    expect(within(dialog).getByText("Painel").className).toContain("sr-only");
    // Non-admin: no invite section exists in the Sheet.
    expect(document.getElementById("panel-invites-toggle")).toBeNull();

    const settingsToggle = document.getElementById(
      "panel-settings-toggle",
    ) as HTMLElement;

    fireEvent.click(settingsToggle);
    expect(settingsToggle.getAttribute("aria-expanded")).toBe("true");
    const spend = screen.getByLabelText(
      "Gasto por tarefa (USDC)",
    ) as HTMLInputElement;
    await waitFor(() => {
      expect(spend.disabled).toBe(false);
    });
    fireEvent.change(spend, { target: { value: "9.99" } });
    const loadsBefore = loadSettingsMock.mock.calls.length;

    await closeSheetWithEscape();

    const reopened = await openSheetViaWidget();
    expect(reopened).toBeTruthy();
    const toggleAfter = document.getElementById(
      "panel-settings-toggle",
    ) as HTMLElement;
    // Accepted cosmetic delta (§7.1): CollapsiblePanel section state
    // resets across Sheet close — but the lifted draft value survives.
    expect(toggleAfter.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggleAfter);
    const spendAfter = screen.getByLabelText(
      "Gasto por tarefa (USDC)",
    ) as HTMLInputElement;
    expect(spendAfter.value).toBe("9.99");
    expect(loadSettingsMock.mock.calls.length).toBe(loadsBefore);
  });

  it("ACC-115: opens directly with no Traces in the panel, sections reachable by role, and the dialog description intact", async () => {
    await enterDevToken(ADMIN_TOKEN());
    const dialog = await openSheetViaWidget();
    // No menu anywhere between widget and panel.
    expect(screen.queryByRole("menu")).toBeNull();
    // D2: Traces leaves the Sheet sections entirely; its hook no
    // longer fetches in the background (FE-2 remounts the owner).
    expect(within(dialog).queryByText("Traces")).toBeNull();
    expect(document.getElementById("panel-traces")).toBeNull();
    expect(loadOwnTracesMock).not.toHaveBeenCalled();
    // Sections reachable by role inside the directly opened dialog.
    expect(
      within(dialog).getByRole("button", { name: "Configurações" }),
    ).toBeTruthy();
    expect(
      within(dialog).getByRole("button", { name: "Convidar usuário" }),
    ).toBeTruthy();
    // SheetDescription wires the dialog's accessible description.
    const describedBy = dialog.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();
    expect(
      document.getElementById(describedBy ?? "")?.textContent,
    ).toBe("Painel do usuário");
  });

  it("ACC-115: invite draft survives Sheet close/reopen (admin)", async () => {
    await enterDevToken(ADMIN_TOKEN());

    await openSheetViaWidget();
    fireEvent.click(
      document.getElementById("panel-invites-toggle") as HTMLElement,
    );
    const emailInput = screen.getByLabelText("E-mail") as HTMLInputElement;
    fireEvent.change(emailInput, {
      target: { value: "convidado@example.com" },
    });
    const adminCheckbox = screen.getByLabelText(
      "Tornar administrador",
    ) as HTMLInputElement;
    fireEvent.click(adminCheckbox);
    expect(adminCheckbox.checked).toBe(true);

    // Close via the vendored Sheet close control (sr-only "Close").
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    await openSheetViaWidget();
    fireEvent.click(
      document.getElementById("panel-invites-toggle") as HTMLElement,
    );
    expect(
      (screen.getByLabelText("E-mail") as HTMLInputElement).value,
    ).toBe("convidado@example.com");
    expect(
      (screen.getByLabelText("Tornar administrador") as HTMLInputElement)
        .checked,
    ).toBe(true);
  });
});

// Plan 63 S4 (§20 pins 3-10): async send via POST /chat/tasks + poll.
// Dev-token entry runs on real timers (waitFor in submitDevToken);
// fake timers are installed only after entry, then advanced in act.
describe("App async chat polling (Plan 63 S4)", () => {
  const TOKEN = makeToken({ sub: "user-sub" });

  function completedPoll(
    taskId: string,
    text: string,
    withCommit = false,
  ): ChatTaskPollCompleted {
    return {
      task_id: taskId,
      session_id: "sess-1",
      status: "completed",
      outcome: {
        text,
        clarification: null,
        commits: withCommit
          ? [
              {
                store: "TiendaLibre",
                product_id: "prod-1",
                coupon_code: "PRIMEIRA30",
              },
            ]
          : [],
        blocked: [],
      },
      task_status: "completed",
    };
  }

  async function flush(ms = 0) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
    await act(async () => {});
  }

  function sendMessage(text: string) {
    fireEvent.change(screen.getByLabelText("Mensagem"), {
      target: { value: text },
    });
    fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
  }

  afterEach(() => {
    vi.useRealTimers();
  });

  it("queued -> running -> completed renders outcome incl. commit chip at backoff boundaries", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    createChatTaskMock.mockResolvedValueOnce({
      task_id: "task-1",
      session_id: "sess-1",
      status: "queued",
    });
    getChatTaskMock
      .mockResolvedValueOnce({
        task_id: "task-1",
        session_id: "sess-1",
        task_status: "queued",
      })
      .mockResolvedValueOnce({
        task_id: "task-1",
        session_id: "sess-1",
        task_status: "running",
      })
      .mockResolvedValueOnce(completedPoll("task-1", "Resposta async.", true));

    sendMessage("quero um fone");
    await flush(0);
    expect(createChatTaskMock).toHaveBeenCalledTimes(1);
    expect(createChatTaskMock).toHaveBeenCalledWith(TOKEN, {
      message: "quero um fone",
    });
    expect(getChatTaskMock).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("Pensando…")).not.toBeNull();

    await flush(999);
    expect(getChatTaskMock).not.toHaveBeenCalled();
    await flush(1);
    expect(getChatTaskMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByLabelText("Pensando…")).not.toBeNull();

    await flush(1999);
    expect(getChatTaskMock).toHaveBeenCalledTimes(1);
    await flush(1);
    expect(getChatTaskMock).toHaveBeenCalledTimes(2);
    expect(screen.queryByLabelText("Pensando…")).not.toBeNull();

    await flush(4999);
    expect(getChatTaskMock).toHaveBeenCalledTimes(2);
    await flush(1);
    expect(getChatTaskMock).toHaveBeenCalledTimes(3);
    expect(getChatTaskMock).toHaveBeenCalledWith(TOKEN, "task-1");
    expect(screen.getByText("Resposta async.")).toBeTruthy();
    expect(document.querySelector(".commit-chip")).not.toBeNull();
    expect(document.body.textContent).toContain("Loja: TiendaLibre");
    expect(screen.queryByLabelText("Pensando…")).toBeNull();
  });

  it("terminal failed renders the FAILED error bubble copy", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValueOnce({
      task_id: "task-1",
      session_id: "sess-1",
      status: "failed",
      task_status: "failed",
      outcome: { text: null, clarification: null, commits: [], blocked: [] },
      spend_total_usdc: 0.01,
    });

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(document.querySelector('[data-slot="bubble"][data-variant="destructive"]')).not.toBeNull();
    expect(
      screen.getByText(
        "Algo deu errado ao concluir sua mensagem. Tente novamente.",
      ),
    ).toBeTruthy();
  });

  it("transient poll network error does not fail the turn", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock
      .mockRejectedValueOnce(new ApiError(0))
      .mockResolvedValueOnce(completedPoll("task-1", "Chegou depois."));

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(document.querySelector('[data-slot="bubble"][data-variant="destructive"]')).toBeNull();
    expect(screen.queryByLabelText("Pensando…")).not.toBeNull();
    await flush(2000);
    expect(screen.getByText("Chegou depois.")).toBeTruthy();
    expect(document.querySelector('[data-slot="bubble"][data-variant="destructive"]')).toBeNull();
  });

  it("poll 401 returns to the session-expired sign-in screen", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockRejectedValueOnce(new ApiError(401));

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(
      screen.getByText("Sua sessão expirou. Entre novamente."),
    ).toBeTruthy();
    expect(
      screen.getByLabelText("Token de desenvolvimento (somente local)"),
    ).toBeTruthy();
  });

  it("poll 404 renders the not-found bubble without expiring the session", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockRejectedValueOnce(new ApiError(404));

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(document.querySelector('[data-slot="bubble"][data-variant="destructive"]')).not.toBeNull();
    expect(
      screen.getByText(
        "Não foi possível encontrar sua mensagem. Tente novamente.",
      ),
    ).toBeTruthy();
    expect(
      screen.queryByLabelText("Token de desenvolvimento (somente local)"),
    ).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("button", { name: /\(encerrada\)/ })).toBeNull();
    expect(
      screen.getByRole("button", { name: /quero um fone/ }),
    ).toBeTruthy();
  });

  it("unmount mid-poll stops polling with no further GETs", async () => {
    const utils = render(<App />);
    await submitDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-1",
      task_status: "running",
    });

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(getChatTaskMock).toHaveBeenCalledTimes(1);

    utils.unmount();
    await flush(60000);
    expect(getChatTaskMock).toHaveBeenCalledTimes(1);
    expect(createChatTaskMock).toHaveBeenCalledTimes(1);
  });

  it("whitespace-only message makes zero createChatTask calls", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    const input = screen.getByLabelText("Mensagem");
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.keyDown(input, { key: "Enter" });
    await flush(5000);
    expect(createChatTaskMock).not.toHaveBeenCalled();
    expect(getChatTaskMock).not.toHaveBeenCalled();
  });

  it("retry after failed issues a NEW create and polls the NEW task id", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    createChatTaskMock
      .mockResolvedValueOnce({
        task_id: "task-old",
        session_id: "sess-1",
        status: "queued",
      })
      .mockResolvedValueOnce({
        task_id: "task-new",
        session_id: "sess-1",
        status: "queued",
      });
    getChatTaskMock
      .mockResolvedValueOnce({
        task_id: "task-old",
        session_id: "sess-1",
        status: "failed",
        task_status: "failed",
        outcome: { text: null, clarification: null, commits: [], blocked: [] },
        spend_total_usdc: 0,
      })
      .mockResolvedValueOnce(
        completedPoll("task-new", "Resposta da nova tarefa."),
      );

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(
      screen.getByText(
        "Algo deu errado ao concluir sua mensagem. Tente novamente.",
      ),
    ).toBeTruthy();
    // ACC-112: exactly one user bubble before retry.
    expect(
      document.querySelectorAll('[data-slot="message"][aria-label="Você"]'),
    ).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: "Tentar novamente" }));
    await flush(0);
    expect(createChatTaskMock).toHaveBeenCalledTimes(2);
    expect(getChatTaskMock).toHaveBeenCalledTimes(1);

    await flush(1000);
    expect(getChatTaskMock).toHaveBeenCalledTimes(2);
    expect(getChatTaskMock.mock.calls[1][1]).toBe("task-new");
    expect(screen.getByText("Resposta da nova tarefa.")).toBeTruthy();
    expect(
      screen.queryByText(
        "Algo deu errado ao concluir sua mensagem. Tente novamente.",
      ),
    ).toBeNull();
    // ACC-112: retry re-sent the same turn — no second user bubble.
    expect(
      document.querySelectorAll('[data-slot="message"][aria-label="Você"]'),
    ).toHaveLength(1);
  });

  it("POST 500 renders the existing default error bubble and never polls", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    createChatTaskMock.mockRejectedValueOnce(new ApiError(500));

    sendMessage("quero um fone");
    await flush(0);
    expect(document.querySelector('[data-slot="bubble"][data-variant="destructive"]')).not.toBeNull();
    expect(
      screen.getByText(
        "Não foi possível enviar sua mensagem. Tente novamente.",
      ),
    ).toBeTruthy();
    await flush(10000);
    expect(createChatTaskMock).toHaveBeenCalledTimes(1);
    expect(getChatTaskMock).not.toHaveBeenCalled();
  });

  it("poll completed with status clarification renders the clarification callout", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValueOnce({
      task_id: "task-1",
      session_id: "sess-1",
      status: "clarification",
      outcome: {
        text: null,
        clarification: "Qual produto você quer?",
        commits: [],
        blocked: [],
      },
      task_status: "completed",
    });

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    const callout = document.querySelector(".clarification-callout");
    expect(callout).not.toBeNull();
    expect(callout?.textContent).toContain("Esclarecimento:");
    expect(screen.getByText(/Qual produto você quer\?/)).toBeTruthy();
  });

  it("polls always running past the cap render the capped copy with retry", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-1",
      task_status: "running",
    });

    sendMessage("quero um fone");
    await flush(0);
    await flush(610000);
    expect(
      screen.getByText(
        "Sua mensagem ainda está sendo processada. Se ela não aparecer, tente novamente.",
      ),
    ).toBeTruthy();
    expect(
      screen.queryByText(
        "Algo deu errado ao concluir sua mensagem. Tente novamente.",
      ),
    ).toBeNull();
    expect(
      screen.getByRole("button", { name: "Tentar novamente" }),
    ).toBeTruthy();
  });

  it("POST create 401 shows session-expired sign-in and never polls", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    createChatTaskMock.mockRejectedValueOnce(new ApiError(401));

    sendMessage("quero um fone");
    await flush(0);
    expect(
      screen.getByText("Sua sessão expirou. Entre novamente."),
    ).toBeTruthy();
    expect(
      screen.getByLabelText("Token de desenvolvimento (somente local)"),
    ).toBeTruthy();
    expect(getChatTaskMock).not.toHaveBeenCalled();
  });
});

// Plan 67 S5c: WS progress frames only update the live thinking line
// while sending; poll stays the ONLY terminal-outcome truth (Q12).
// The fake manager (mocked above) records lifecycle calls and lets
// these tests emit frames through App's captured onProgress callback.
describe("App WS progress consumption (Plan 67 S5c)", () => {
  const TOKEN = makeToken({ sub: "user-sub" });
  const START_MESSAGE = "Consultando as opções de entrega...";

  function frame(over: Partial<WsProgressFrame> = {}): WsProgressFrame {
    return {
      type: "progress",
      seq: 1,
      task_id: "task-1",
      tool: "shipping_quotes",
      phase: "start",
      message: START_MESSAGE,
      ts: "2026-12-15T18:00:00+00:00",
      ...over,
    };
  }

  function emitFrameWs(f: WsProgressFrame) {
    act(() => {
      wsHarness.onProgress?.(f);
    });
  }

  async function flush(ms = 0) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
    await act(async () => {});
  }

  function sendMessage(text: string) {
    fireEvent.change(screen.getByLabelText("Mensagem"), {
      target: { value: text },
    });
    fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
  }

  beforeEach(() => {
    wsHarness.createCount = 0;
    wsHarness.ensureConnectedCount = 0;
    wsHarness.closeCount = 0;
    wsHarness.activeTaskIds.length = 0;
    wsHarness.onProgress = null;
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("calls ensureConnected after the authenticated view mounts (dev-token path)", async () => {
    await enterDevToken(TOKEN);
    expect(wsHarness.createCount).toBeGreaterThanOrEqual(1);
    expect(wsHarness.ensureConnectedCount).toBeGreaterThanOrEqual(1);
  });

  it("renders an in-flight task frame message verbatim as the thinking text", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-1",
      task_status: "running",
    });

    sendMessage("quero um fone");
    await flush(0);
    expect(wsHarness.activeTaskIds).toContain("task-1");

    emitFrameWs(frame());
    expect(screen.getByText(START_MESSAGE)).toBeTruthy();
    expect(screen.queryByLabelText("Pensando…")).not.toBeNull();
  });

  it("renders a blocked-phase frame verbatim, replacing the start copy, until the terminal poll clears it", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-1",
      task_status: "running",
    });

    sendMessage("quero um fone");
    await flush(0);
    emitFrameWs(frame());
    expect(screen.getByText(START_MESSAGE)).toBeTruthy();

    emitFrameWs(
      frame({
        seq: 2,
        phase: "blocked",
        message: "Não foi possível consultar as opções de entrega.",
      }),
    );
    expect(
      screen.getByText("Não foi possível consultar as opções de entrega."),
    ).toBeTruthy();
    expect(screen.queryByText(START_MESSAGE)).toBeNull();
    expect(screen.queryByLabelText("Pensando…")).not.toBeNull();

    // Complete the poll the same way sibling tests do so no
    // fake-timer poll state leaks into the next test.
    getChatTaskMock.mockResolvedValueOnce({
      task_id: "task-1",
      session_id: "sess-1",
      status: "completed",
      outcome: {
        text: "Concluído após bloqueio.",
        clarification: null,
        commits: [],
        blocked: [],
      },
      task_status: "completed",
    });
    await flush(1000);
    expect(screen.getByText("Concluído após bloqueio.")).toBeTruthy();
    expect(
      screen.queryByText("Não foi possível consultar as opções de entrega."),
    ).toBeNull();
    expect(screen.queryByLabelText("Pensando…")).toBeNull();
  });

  it("ignores a frame for a foreign task_id (thinking line unchanged)", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-1",
      task_status: "running",
    });

    sendMessage("quero um fone");
    await flush(0);
    emitFrameWs(frame({ task_id: "other-task" }));
    expect(screen.queryByText(START_MESSAGE)).toBeNull();
    expect(screen.queryByLabelText("Pensando…")).not.toBeNull();
  });

  it("zero frames ever: poll completion still renders the outcome and no thinking text", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock
      .mockResolvedValueOnce({
        task_id: "task-1",
        session_id: "sess-1",
        task_status: "running",
      })
      .mockResolvedValueOnce({
        task_id: "task-1",
        session_id: "sess-1",
        status: "completed",
        outcome: {
          text: "Resposta sem frames.",
          clarification: null,
          commits: [],
          blocked: [],
        },
        task_status: "completed",
      });

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    await flush(2000);
    expect(screen.getByText("Resposta sem frames.")).toBeTruthy();
    expect(screen.queryByText(START_MESSAGE)).toBeNull();
    expect(screen.queryByLabelText("Pensando…")).toBeNull();
  });

  it("a terminal poll clears the thinking text (frames never outlive the turn)", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-1",
      task_status: "running",
    });

    sendMessage("quero um fone");
    await flush(0);
    emitFrameWs(frame());
    expect(screen.getByText(START_MESSAGE)).toBeTruthy();

    getChatTaskMock.mockResolvedValueOnce({
      task_id: "task-1",
      session_id: "sess-1",
      status: "completed",
      outcome: {
        text: "Concluído.",
        clarification: null,
        commits: [],
        blocked: [],
      },
      task_status: "completed",
    });
    await flush(1000);
    expect(screen.getByText("Concluído.")).toBeTruthy();
    expect(screen.queryByText(START_MESSAGE)).toBeNull();
    expect(screen.queryByLabelText("Pensando…")).toBeNull();
  });

  it("poll 401 (session-expired) closes the progress socket", async () => {
    await enterDevToken(TOKEN);
    vi.useFakeTimers();
    getChatTaskMock.mockRejectedValueOnce(new ApiError(401));

    sendMessage("quero um fone");
    await flush(0);
    emitFrameWs(frame());
    expect(screen.getByText(START_MESSAGE)).toBeTruthy();

    const closeBaseline = wsHarness.closeCount;
    await flush(1000);
    expect(
      screen.getByText("Sua sessão expirou. Entre novamente."),
    ).toBeTruthy();
    expect(wsHarness.closeCount).toBeGreaterThan(closeBaseline);
  });

  it("sign-out closes the progress socket after a turn frame", async () => {
    await enterDevToken(TOKEN);
    getChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-1",
      task_status: "running",
    });

    sendMessage("quero um fone");
    await waitFor(() => {
      expect(wsHarness.activeTaskIds).toContain("task-1");
    });
    emitFrameWs(frame());
    expect(screen.getByText(START_MESSAGE)).toBeTruthy();

    const closeBaseline = wsHarness.closeCount;
    const dialog = await openSheetViaWidget();
    fireEvent.click(within(dialog).getByRole("button", { name: "Sair" }));
    await screen.findByLabelText(
      "Token de desenvolvimento (somente local)",
    );
    expect(wsHarness.closeCount).toBeGreaterThan(closeBaseline);
  });
});

// Plan 80 FE-2 (ACC-119/120): the header Traces toggle owns the split;
// opening loads fresh traces, a terminal poll refreshes an OPEN split
// only (rows stay while reloading, button disabled in flight), and a
// closed split never fetches on terminal turns.
describe("App traces split toggle + auto-refresh (Plan 80 FE-2, ACC-120)", () => {
  const TOKEN = makeToken({ sub: "user-sub" });

  // Session-filtered traces (slice/traces-session-filter): an unsent
  // conversation (sessionId null) now short-circuits without fetching,
  // so these ACC-120 open/terminal legs seed one real session (sess-1)
  // which hydrate auto-opens on sign-in.
  beforeEach(() => {
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-1",
          title: "quero um fone",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 1,
      limit: 100,
    });
  });

  function tracesResponse(taskId: string) {
    return {
      traces: [
        {
          task_id: taskId,
          user_id: "user-sub",
          created_at: "2026-12-15T10:00:00+00:00",
          status: "completed",
          cap_usdc: 0.05,
          spend_total_usdc: 0,
          commits: [],
          blocked: [],
          tool_calls: [
            {
              seq: 1,
              tool: "product_catalog",
              kind: "free",
              outcome: "done",
              spend_usdc: 0,
            },
          ],
        },
      ],
      count: 1,
      limit: 20,
      user_id: "user-sub",
    };
  }

  function tracesToggle(): HTMLButtonElement {
    return screen.getByRole("button", {
      name: "Traces",
    }) as HTMLButtonElement;
  }

  function refreshTracesButton(): HTMLButtonElement {
    return screen.getByRole("button", {
      name: "Atualizar traces",
    }) as HTMLButtonElement;
  }

  async function flush(ms = 0) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
    await act(async () => {});
  }

  function sendMessage(text: string) {
    fireEvent.change(screen.getByLabelText("Mensagem"), {
      target: { value: text },
    });
    fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
  }

  afterEach(() => {
    vi.useRealTimers();
  });

  it("fetches nothing on mount while closed and loads fresh on open", async () => {
    loadOwnTracesMock.mockResolvedValue(tracesResponse("task-trace-1"));
    await enterDevToken(TOKEN);
    expect(loadOwnTracesMock).not.toHaveBeenCalled();
    expect(tracesToggle().getAttribute("aria-pressed")).toBe("false");
    expect(document.querySelector(".traces-pane")).toBeNull();
    expect(document.querySelector(".app-main--split")).toBeNull();

    fireEvent.click(tracesToggle());
    expect(tracesToggle().getAttribute("aria-pressed")).toBe("true");
    expect(document.querySelector(".app-main--split")).not.toBeNull();
    expect(await screen.findByText("task-trace-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(loadOwnTracesMock).toHaveBeenCalledWith(TOKEN, "sess-1");
  });

  it("shows the visible Mostrar traces caption inside the Traces toggle", async () => {
    await enterDevToken(TOKEN);
    const toggle = tracesToggle();
    // Accessible name/title stay "Traces" (aria-label owns the name);
    // the caption is visible stacked text, never sr-only, icon intact.
    expect(toggle.getAttribute("aria-label")).toBe("Traces");
    expect(toggle.getAttribute("title")).toBe("Traces");
    const label = toggle.querySelector(".traces-toggle-label");
    expect(label?.textContent).toBe("Mostrar traces");
    expect(label?.classList.contains("sr-only")).toBe(false);
    expect(toggle.querySelector("svg")).not.toBeNull();
  });

  it("fires no traces fetch for a terminal turn while closed", async () => {
    loadOwnTracesMock.mockResolvedValue(tracesResponse("task-trace-1"));
    await enterDevToken(TOKEN);
    vi.useFakeTimers();

    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(screen.getByText("Resposta do agente.")).toBeTruthy();
    expect(loadOwnTracesMock).not.toHaveBeenCalled();
  });

  it("auto-refreshes an open split on a terminal turn, keeping rows while reloading", async () => {
    loadOwnTracesMock.mockResolvedValueOnce(tracesResponse("task-trace-1"));
    await enterDevToken(TOKEN);
    fireEvent.click(tracesToggle());
    expect(await screen.findByText("task-trace-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);

    let resolveReload: (value: ReturnType<typeof tracesResponse>) => void =
      () => {};
    loadOwnTracesMock.mockReturnValueOnce(
      new Promise<ReturnType<typeof tracesResponse>>((resolve) => {
        resolveReload = resolve;
      }),
    );
    vi.useFakeTimers();
    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(screen.getByText("Resposta do agente.")).toBeTruthy();
    // Terminal poll while open triggered exactly one reload...
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
    // ...with the button disabled and stale rows still visible.
    expect(refreshTracesButton().disabled).toBe(true);
    expect(screen.getByText("task-trace-1")).toBeTruthy();

    await act(async () => {
      resolveReload(tracesResponse("task-trace-2"));
    });
    vi.useRealTimers();
    expect(await screen.findByText("task-trace-2")).toBeTruthy();
    expect(refreshTracesButton().disabled).toBe(false);
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
  });

  it("disables the circular refresh while a manual reload is in flight", async () => {
    let resolveFetch: (value: ReturnType<typeof tracesResponse>) => void =
      () => {};
    loadOwnTracesMock.mockReturnValueOnce(
      new Promise<ReturnType<typeof tracesResponse>>((resolve) => {
        resolveFetch = resolve;
      }),
    );
    await enterDevToken(TOKEN);
    fireEvent.click(tracesToggle());
    // loadTraces awaits resolveToken before calling loadOwnTraces, so
    // the call lands on a microtask after the click render.
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    });
    expect(refreshTracesButton().disabled).toBe(true);
    fireEvent.click(refreshTracesButton());
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);

    await act(async () => {
      resolveFetch(tracesResponse("task-trace-1"));
    });
    expect(await screen.findByText("task-trace-1")).toBeTruthy();
    expect(refreshTracesButton().disabled).toBe(false);
  });

  async function openSplitWithOneFetch() {
    loadOwnTracesMock.mockResolvedValue(tracesResponse("task-trace-1"));
    await enterDevToken(TOKEN);
    fireEvent.click(tracesToggle());
    expect(await screen.findByText("task-trace-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
  }

  it("auto-refreshes an open split on a failed terminal turn (ACC-120)", async () => {
    await openSplitWithOneFetch();
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValueOnce({
      task_id: "task-1",
      session_id: "sess-1",
      status: "failed",
      task_status: "failed",
      outcome: { text: null, clarification: null, commits: [], blocked: [] },
      spend_total_usdc: 0,
    });
    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
  });

  it("auto-refreshes an open split on a not-found terminal turn (ACC-120)", async () => {
    await openSplitWithOneFetch();
    vi.useFakeTimers();
    getChatTaskMock.mockRejectedValueOnce(new ApiError(404));
    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
  });

  it("auto-refreshes an open split on an other-error terminal turn (ACC-120)", async () => {
    await openSplitWithOneFetch();
    vi.useFakeTimers();
    getChatTaskMock.mockRejectedValueOnce(new ApiError(403));
    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
  });

  it("auto-refreshes an open split on a capped terminal turn (ACC-120)", async () => {
    await openSplitWithOneFetch();
    vi.useFakeTimers();
    getChatTaskMock.mockResolvedValue({
      task_id: "task-1",
      session_id: "sess-1",
      task_status: "running",
    });
    sendMessage("quero um fone");
    await flush(0);
    await flush(610000);
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
  });

  it("does not reload on an expired terminal turn while open (ACC-120)", async () => {
    await openSplitWithOneFetch();
    vi.useFakeTimers();
    getChatTaskMock.mockRejectedValueOnce(new ApiError(401));
    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    // The open fetch stands alone: expired resets the session slate
    // instead of reloading the split.
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(
      screen.getByLabelText("Token de desenvolvimento (somente local)"),
    ).toBeTruthy();
  });

  it("reads the open flag at terminal time: closing mid-poll suppresses the reload (ACC-120)", async () => {
    await openSplitWithOneFetch();
    vi.useFakeTimers();
    sendMessage("quero um fone");
    await flush(0);
    fireEvent.click(tracesToggle());
    await flush(1000);
    expect(screen.getByText("Resposta do agente.")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
  });

  // --- Session-filtered traces on conversation switch (slice) ---
  const SESS_1_STUB = {
    session_id: "sess-1",
    title: "quero um fone",
    created_at: "2026-12-14T09:00:00+00:00",
    updated_at: "2026-12-14T10:00:00+00:00",
  };
  const SESS_2_STUB = {
    session_id: "sess-2",
    title: "segunda conversa",
    created_at: "2026-12-14T08:00:00+00:00",
    updated_at: "2026-12-14T09:00:00+00:00",
  };

  function seedTwoSessionsWithDetails() {
    loadSessionsMock.mockResolvedValue({
      sessions: [SESS_1_STUB, SESS_2_STUB],
      count: 2,
      limit: 100,
    });
    loadSessionMock.mockImplementation(
      async (_token: string, sessionId: string) =>
        detailWithAssistant(sessionId, `resposta ${sessionId}`),
    );
  }

  it("reloads traces for the newly selected conversation while open, and back", async () => {
    seedTwoSessionsWithDetails();
    loadOwnTracesMock.mockImplementation(
      async (_token: string, sessionId?: string | null) =>
        tracesResponse(
          sessionId === "sess-2" ? "task-trace-s2" : "task-trace-s1",
        ),
    );
    await enterDevToken(TOKEN);
    expect(await screen.findByText("resposta sess-1")).toBeTruthy();

    fireEvent.click(tracesToggle());
    expect(await screen.findByText("task-trace-s1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(loadOwnTracesMock).toHaveBeenCalledWith(TOKEN, "sess-1");

    const items = document.querySelectorAll(".conversation-item");
    expect(items).toHaveLength(2);
    fireEvent.click(items[1] as HTMLElement);
    expect(await screen.findByText("task-trace-s2")).toBeTruthy();
    expect(screen.queryByText("task-trace-s1")).toBeNull();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(2);
    expect(loadOwnTracesMock).toHaveBeenLastCalledWith(TOKEN, "sess-2");

    fireEvent.click(items[0] as HTMLElement);
    expect(await screen.findByText("task-trace-s1")).toBeTruthy();
    expect(loadOwnTracesMock.mock.calls).toEqual([
      [TOKEN, "sess-1"],
      [TOKEN, "sess-2"],
      [TOKEN, "sess-1"],
    ]);
  });

  it("Nova conversa while open shows the empty copy and fetches nothing for the fresh conversation", async () => {
    loadOwnTracesMock.mockResolvedValue(tracesResponse("task-trace-1"));
    await enterDevToken(TOKEN);
    fireEvent.click(tracesToggle());
    expect(await screen.findByText("task-trace-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(loadOwnTracesMock).toHaveBeenCalledWith(TOKEN, "sess-1");

    fireEvent.click(screen.getByRole("button", { name: "Nova conversa" }));
    expect(
      await screen.findByText("Nenhum trace nesta conversa ainda"),
    ).toBeTruthy();
    expect(screen.queryByText("task-trace-1")).toBeNull();
    // No fetch was issued for the fresh (session-less) conversation.
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
  });

  it("switching conversation while the split is closed fetches no traces", async () => {
    seedTwoSessionsWithDetails();
    await enterDevToken(TOKEN);
    expect(await screen.findByText("resposta sess-1")).toBeTruthy();
    expect(loadOwnTracesMock).not.toHaveBeenCalled();

    const items = document.querySelectorAll(".conversation-item");
    expect(items).toHaveLength(2);
    fireEvent.click(items[1] as HTMLElement);
    expect(await screen.findByText("resposta sess-2")).toBeTruthy();
    await act(async () => {});
    expect(loadOwnTracesMock).not.toHaveBeenCalled();
  });

  it("first-send session adoption does not double-fetch traces while open", async () => {
    loadSessionsMock.mockResolvedValue({ sessions: [], count: 0, limit: 100 });
    loadOwnTracesMock.mockResolvedValue(tracesResponse("task-trace-1"));
    await enterDevToken(TOKEN);
    fireEvent.click(tracesToggle());
    // Fresh welcome conversation: null session short-circuits.
    expect(
      await screen.findByText("Nenhum trace nesta conversa ainda"),
    ).toBeTruthy();
    expect(loadOwnTracesMock).not.toHaveBeenCalled();

    vi.useFakeTimers();
    sendMessage("quero um fone");
    await flush(0);
    await flush(1000);
    expect(screen.getByText("Resposta do agente.")).toBeTruthy();
    // Exactly one fetch: the terminal refresh under the adopted sess-1.
    // Adoption itself (same conversation id) must not re-fire the effect.
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    expect(loadOwnTracesMock).toHaveBeenCalledWith(TOKEN, "sess-1");
  });

  it("pins TERMINAL_REFRESH_KINDS to exactly the five refresh kinds (ACC-120)", () => {
    const appSource = readFileSync(
      join(process.cwd(), "src/App.tsx"),
      "utf8",
    );
    const match = appSource.match(
      /TERMINAL_REFRESH_KINDS = \[([\s\S]*?)\] as const/,
    );
    expect(match).not.toBeNull();
    const kinds = [...(match?.[1] ?? "").matchAll(/"([^"]+)"/g)].map(
      (m) => m[1],
    );
    expect(kinds).toEqual([
      "completed",
      "failed",
      "not-found",
      "other-error",
      "capped",
    ]);
  });
});

// Plan 80 §B.7.8: hydrated star state, optimistic starred-first
// move on toggle, and wholesale rollback on API reject.
describe("App session star (Plan 80 §B.7.8)", () => {
  const TOKEN = makeToken({ sub: "user-sub" });

  async function seedTwoUnstarred() {
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-new",
          title: "conversa um",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T11:00:00+00:00",
        },
        {
          session_id: "sess-old",
          title: "conversa dois",
          created_at: "2026-12-14T08:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
      ],
      count: 2,
      limit: 100,
    });
    await enterDevToken(TOKEN);
    expect(
      await screen.findByRole("button", { name: /conversa um/ }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /conversa dois/ }),
    ).toBeTruthy();
  }

  function rowWith(title: string): HTMLElement {
    const rows = document.querySelectorAll(".conversation-row");
    for (const row of Array.from(rows)) {
      if (row.textContent?.includes(title)) {
        return row as HTMLElement;
      }
    }
    throw new Error(`no conversation row for ${title}`);
  }

  function itemOrder(): string[] {
    return Array.from(document.querySelectorAll(".conversation-item")).map(
      (el) => el.textContent ?? "",
    );
  }

  it("hydrate stub with starred:true renders pressed Desfavoritar", async () => {
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-new",
          title: "conversa um",
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T11:00:00+00:00",
        },
        {
          session_id: "sess-old",
          title: "conversa dois",
          created_at: "2026-12-14T08:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
          starred: true,
        },
      ],
      count: 2,
      limit: 100,
    });
    await enterDevToken(TOKEN);
    expect(
      await screen.findByRole("button", { name: /conversa um/ }),
    ).toBeTruthy();
    const starOn = within(rowWith("conversa dois")).getByRole("button", {
      name: "Desfavoritar conversa",
    });
    expect(starOn.getAttribute("aria-pressed")).toBe("true");
    const starOff = within(rowWith("conversa um")).getByRole("button", {
      name: "Favoritar conversa",
    });
    expect(starOff.getAttribute("aria-pressed")).toBe("false");
  });

  it("toggle calls setSessionStarred(token, sessionId, true), presses star and moves row first", async () => {
    await seedTwoUnstarred();
    const star = within(rowWith("conversa dois")).getByRole("button", {
      name: "Favoritar conversa",
    });
    fireEvent.click(star);
    await waitFor(() => {
      expect(setSessionStarredMock).toHaveBeenCalledWith(
        TOKEN,
        "sess-old",
        true,
      );
    });
    const pressed = await within(rowWith("conversa dois")).findByRole(
      "button",
      { name: "Desfavoritar conversa" },
    );
    expect(pressed.getAttribute("aria-pressed")).toBe("true");
    const order = itemOrder();
    expect(order).toHaveLength(2);
    expect(order[0]).toContain("conversa dois");
    expect(order[1]).toContain("conversa um");
  });

  it("API reject rolls back star state and original order", async () => {
    setSessionStarredMock.mockRejectedValue(new ApiError(500));
    await seedTwoUnstarred();
    const star = within(rowWith("conversa dois")).getByRole("button", {
      name: "Favoritar conversa",
    });
    fireEvent.click(star);
    await waitFor(() => {
      const back = within(rowWith("conversa dois")).getByRole("button", {
        name: "Favoritar conversa",
      });
      expect(back.getAttribute("aria-pressed")).toBe("false");
    });
    const order = itemOrder();
    expect(order).toHaveLength(2);
    expect(order[0]).toContain("conversa um");
    expect(order[1]).toContain("conversa dois");
  });
});
