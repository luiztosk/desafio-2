// @vitest-environment jsdom
// App-level traces visibility + session restore (Plan 69 §D-E/§D-F):
// the "Traces" panel shows for every authenticated user (admin gate
// removed; invites stay admin-only), sign-in hydrates server session
// stubs from GET /sessions, detail loads lazily on first select, and
// an account switch resets the local slate. Settings load remains
// the entry call alongside the session list. The Amplify wrapper
// (lib/auth) is stubbed so importing App never touches aws-amplify.

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type {
  ChatTaskPollCompleted,
  SettingsPayload,
  SessionDetailView,
} from "./types";
import { installMessageScrollerTestStubs } from "./test/messageScrollerStubs";

vi.mock("./apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./apiClient")>();
  return {
    ...actual,
    loadSettings: vi.fn(),
    saveSettings: vi.fn(),
    sendChatMessage: vi.fn(),
    createChatTask: vi.fn(),
    getChatTask: vi.fn(),
    loadAdminTraces: vi.fn(),
    loadOwnTraces: vi.fn(),
    loadSessions: vi.fn(),
    loadSession: vi.fn(),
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

installMessageScrollerTestStubs();

import App from "./App";
import {
  ApiError,
  createChatTask,
  getChatTask,
  loadOwnTraces,
  loadSession,
  loadSessions,
  loadSettings,
} from "./apiClient";

const loadSettingsMock = vi.mocked(loadSettings);
const loadSessionsMock = vi.mocked(loadSessions);
const loadSessionMock = vi.mocked(loadSession);
const loadOwnTracesMock = vi.mocked(loadOwnTraces);
const createChatTaskMock = vi.mocked(createChatTask);
const getChatTaskMock = vi.mocked(getChatTask);

const ECHO: SettingsPayload = {
  postal_code: null,
  shipping_method: null,
  customer_profile: {},
  per_turn_spending_usdc: 0,
};

const EMPTY_DETAIL: SessionDetailView = {
  session_id: "sess-1",
  title: "quero um fone",
  created_at: "2026-12-14T09:00:00+00:00",
  updated_at: "2026-12-14T10:00:00+00:00",
  agent_state: {},
  history: [],
};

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
  loadSettingsMock.mockResolvedValue(ECHO);
  loadSessionsMock.mockResolvedValue({ sessions: [], count: 0, limit: 100 });
  loadSessionMock.mockResolvedValue(EMPTY_DETAIL);
  loadOwnTracesMock.mockResolvedValue({
    traces: [],
    count: 0,
    limit: 20,
    user_id: "user-sub",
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

describe("App traces panel visibility (Plan 69 §D-F)", () => {
  it.each([
    ["admins claims", makeToken({ sub: "admin-sub", "cognito:groups": ["Admins"] })],
    ["non-admin groups", makeToken({ sub: "user-sub", "cognito:groups": ["Users"] })],
    ["no groups", makeToken({ sub: "user-sub" })],
    ["opaque token", "opaque-dev-token-value"],
  ])("shows the collapsed Traces toggle for %s", async (_label, token) => {
    await enterDevToken(token);
    // Plan 71 §D2: the side panel starts hidden behind the user
    // widget, so role queries need hidden:true.
    const toggle = await screen.findByRole("button", {
      name: "Traces",
      hidden: true,
    });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(toggle.getAttribute("aria-controls")).toBe("panel-traces-body");
    expect(document.getElementById("panel-traces-body")).not.toBeNull();
    // Own-traces panel has no manual user/limit inputs.
    expect(screen.queryByLabelText("ID do usuário (sub)")).toBeNull();
    expect(screen.queryByLabelText("Limite")).toBeNull();
  });
});

describe("App session restore (Plan 69 §D-E)", () => {
  it("hydrates server stubs on sign-in without fetching details", async () => {
    const token = makeToken({ sub: "user-sub" });
    loadSessionsMock.mockResolvedValue({
      sessions: [
        {
          session_id: "sess-1",
          title: "a".repeat(50),
          created_at: "2026-12-14T09:00:00+00:00",
          updated_at: "2026-12-14T10:00:00+00:00",
        },
        {
          session_id: "sess-2",
          title: "segunda conversa",
          created_at: "2026-12-14T08:00:00+00:00",
          updated_at: "2026-12-14T09:00:00+00:00",
        },
      ],
      count: 2,
      limit: 100,
    });
    await enterDevToken(token);
    expect(loadSessionsMock).toHaveBeenCalledWith(token);
    expect(
      await screen.findByRole("button", { name: new RegExp(`${"a".repeat(40)}…`) }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: /segunda conversa/ }),
    ).toBeTruthy();
    // Lazy: no detail fetch at list time.
    expect(loadSessionMock).not.toHaveBeenCalled();
  });

  it("loads detail lazily on first select and never refetches", async () => {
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
    loadSessionMock.mockResolvedValue({
      ...EMPTY_DETAIL,
      history: [
        { role: "user", content: "quero um fone" },
        {
          role: "assistant",
          content: "Aqui está.",
          status: "completed",
          clarification: null,
          task_id: "task-9",
          commits: [
            { store: "TiendaLibre", product_id: "prod-1", coupon_code: "PRIMEIRA30" },
          ],
          blocked: [],
        },
      ],
    });
    const token = makeToken({ sub: "user-sub" });
    await enterDevToken(token);
    const sidebarButton = await screen.findByRole("button", {
      name: /quero um fone/,
    });
    fireEvent.click(sidebarButton);
    expect(await screen.findByText("Aqui está.")).toBeTruthy();
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
    expect(loadSessionMock).toHaveBeenCalledWith(token, "sess-1");
    expect(screen.getByText("Loja: TiendaLibre")).toBeTruthy();

    fireEvent.click(sidebarButton);
    await waitFor(() => {
      expect(loadSessionMock).toHaveBeenCalledTimes(1);
    });
  });

  it("marks detail 403 closed without refetching on reselect", async () => {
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
    loadSessionMock.mockRejectedValue(new ApiError(403));
    await enterDevToken(makeToken({ sub: "user-sub" }));
    const sidebarButton = await screen.findByRole("button", {
      name: /quero um fone/,
    });
    fireEvent.click(sidebarButton);
    expect(
      await screen.findByText("Esta conversa não está acessível."),
    ).toBeTruthy();
    const closedButton = await screen.findByRole("button", {
      name: /quero um fone \(encerrada\)/,
    });
    fireEvent.click(closedButton);
    expect(loadSessionMock).toHaveBeenCalledTimes(1);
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

    // Plan 71 §D2: AccountPanel renders inline in the side panel
    // (no "Conta" collapsible); open it via the user widget toggle.
    fireEvent.click(document.getElementById("user-widget-toggle") as HTMLElement);
    fireEvent.click(screen.getByRole("button", { name: "Sair" }));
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
    loadOwnTracesMock.mockResolvedValue({
      traces: [],
      count: 0,
      limit: 20,
      user_id: "user-b",
    });
    await submitDevToken(makeToken({ sub: "user-b" }));
    expect(
      await screen.findByRole("button", { name: /conversa da conta B/ }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: /conversa da conta A/ }),
    ).toBeNull();
    expect(loadSessionsMock).toHaveBeenCalledTimes(1);
  });
});

// Plan 71 §D2/§D6: the sole Sair button lives inside #side-panel
// (mounted while hidden, never duplicated), no Conta collapsible panel
// remains, and the header widget toggles the panel open/closed.
describe("App side panel and sign-out placement (Plan 71 §D2)", () => {
  it("renders the single Sair inside #side-panel and toggles visibility", async () => {
    await enterDevToken(
      makeToken({ sub: "user-sub", email: "root@example.com" }),
    );

    const panel = document.getElementById("side-panel");
    expect(panel).not.toBeNull();
    // Default closed, but children stay mounted (hidden only).
    expect(panel?.hasAttribute("hidden")).toBe(true);

    const sairButtons = screen.getAllByRole("button", {
      name: "Sair",
      hidden: true,
    });
    expect(sairButtons).toHaveLength(1);
    expect(panel?.contains(sairButtons[0])).toBe(true);
    expect(document.querySelector('[aria-label="Conta"]')).toBeNull();

    const toggle = document.getElementById("user-widget-toggle");
    expect(toggle?.getAttribute("aria-expanded")).toBe("false");
    expect(toggle?.getAttribute("aria-controls")).toBe("side-panel");

    fireEvent.click(toggle as HTMLElement);
    expect(panel?.hasAttribute("hidden")).toBe(false);
    expect(toggle?.getAttribute("aria-expanded")).toBe("true");

    fireEvent.click(screen.getByRole("button", { name: "Fechar painel" }));
    expect(panel?.hasAttribute("hidden")).toBe(true);
    expect(toggle?.getAttribute("aria-expanded")).toBe("false");
    // Still mounted after closing again (no conditional unmount).
    expect(
      screen.getAllByRole("button", { name: "Sair", hidden: true }),
    ).toHaveLength(1);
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
