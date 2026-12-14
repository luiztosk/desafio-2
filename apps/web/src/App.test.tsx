// @vitest-environment jsdom
// App-level traces visibility + session restore (Plan 69 §D-E/§D-F):
// the "Traces" panel shows for every authenticated user (admin gate
// removed; invites stay admin-only), sign-in hydrates server session
// stubs from GET /sessions, detail loads lazily on first select, and
// an account switch resets the local slate. Settings load remains
// the entry call alongside the session list. The Amplify wrapper
// (lib/auth) is stubbed so importing App never touches aws-amplify.

import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SettingsPayload, SessionDetailView } from "./types";

vi.mock("./apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./apiClient")>();
  return {
    ...actual,
    loadSettings: vi.fn(),
    saveSettings: vi.fn(),
    sendChatMessage: vi.fn(),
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

import App from "./App";
import {
  ApiError,
  loadOwnTraces,
  loadSession,
  loadSessions,
  loadSettings,
} from "./apiClient";

const loadSettingsMock = vi.mocked(loadSettings);
const loadSessionsMock = vi.mocked(loadSessions);
const loadSessionMock = vi.mocked(loadSession);
const loadOwnTracesMock = vi.mocked(loadOwnTraces);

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
