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
  within,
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
import { signOutUser } from "./lib/auth";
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
const signOutUserMock = vi.mocked(signOutUser);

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
  signOutUserMock.mockResolvedValue(undefined);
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

// Plan 78 P2-3 (ACC-115): the avatar menu is the only way into the Sheet.
// jsdom-verified driving: ArrowDown opens the Radix menu (pointerdown is
// unreliable under jsdom — see ui-primitives probe), a plain click on the
// menuitem selects it, and Escape on the dialog closes the Sheet.
async function openAvatarMenu(): Promise<HTMLElement> {
  const trigger = screen.getByRole("button", { name: /Sessão ativa|@/ });
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  expect(trigger.getAttribute("aria-expanded")).toBe("true");
  return trigger;
}

async function openSectionViaMenu(itemName: string): Promise<HTMLElement> {
  await openAvatarMenu();
  fireEvent.click(await screen.findByRole("menuitem", { name: itemName }));
  return screen.findByRole("dialog");
}

async function closeSheetWithEscape() {
  fireEvent.keyDown(await screen.findByRole("dialog"), { key: "Escape" });
  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
}

describe("App traces panel visibility (Plan 69 §D-F)", () => {
  it.each([
    ["admins claims", makeToken({ sub: "admin-sub", "cognito:groups": ["Admins"] })],
    ["non-admin groups", makeToken({ sub: "user-sub", "cognito:groups": ["Users"] })],
    ["no groups", makeToken({ sub: "user-sub" })],
    ["opaque token", "opaque-dev-token-value"],
  ])("shows the collapsed Traces toggle for %s", async (_label, token) => {
    await enterDevToken(token);
    // Plan 78 P2-3: Sheet content unmounts while closed, so the toggle
    // is reached through the avatar menu (preserved Plan 69 law: Traces
    // shows for EVERY authenticated user, admin and non-admin alike).
    await openSectionViaMenu("Traces");
    const toggle = await screen.findByRole("button", { name: "Traces" });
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

    // Plan 78 P2-3: sign-out lives in the avatar menu (sole Sair);
    // open the menu and pick it.
    await openAvatarMenu();
    fireEvent.click(await screen.findByRole("menuitem", { name: "Sair" }));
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

// Plan 78 P2-3 (§5.2 pin-breaks executed): the Plan 71 §D2 pins —
// sole Sair mounted inside #side-panel, aria-controls="side-panel"
// toggle sequence — retire to Radix trigger/menu semantics + the
// Sheet sequence. Sole-sign-out law relocated, never duplicated:
// 0 "Sair" in the DOM while menu+sheet are closed, exactly one
// menuitem while the menu is open. AccountPanel assertions (email /
// badge / sign-out handler) migrated here (label + menu item).
describe("App avatar menu + Sheet (Plan 78 P2-3, ACC-115)", () => {
  const ADMIN_TOKEN = () =>
    makeToken({
      sub: "admin-sub",
      email: "root@example.com",
      "cognito:groups": ["Admins"],
    });

  it("holds the sole Sair in the avatar menu only and signs out once", async () => {
    await enterDevToken(ADMIN_TOKEN());

    // Closed: no Sair anywhere in the DOM, no inline panel residue.
    expect(screen.queryByText("Sair")).toBeNull();
    expect(document.getElementById("side-panel")).toBeNull();
    const trigger = screen.getByRole("button", { name: /root@example\.com/ });
    expect(trigger.getAttribute("aria-haspopup")).toBe("menu");
    expect(trigger.getAttribute("aria-expanded")).toBe("false");

    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    const menu = screen.getByRole("menu");
    // Migrated AccountPanel pins: identity line + admin badge in label.
    expect(within(menu).getByText("root@example.com")).toBeTruthy();
    expect(within(menu).getByText("Administrador")).toBeTruthy();
    expect(screen.getAllByText("Sair")).toHaveLength(1);
    const sairItem = within(menu).getByRole("menuitem", { name: "Sair" });

    // Escape closes the menu; Sair leaves the DOM with it.
    fireEvent.keyDown(document.activeElement as HTMLElement, {
      key: "Escape",
    });
    await waitFor(() => {
      expect(screen.queryByRole("menu")).toBeNull();
    });
    expect(trigger.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByText("Sair")).toBeNull();

    await openAvatarMenu();
    fireEvent.click(
      await screen.findByRole("menuitem", { name: "Sair" }),
    );
    expect(sairItem).toBeTruthy();
    await screen.findByLabelText("Token de desenvolvimento (somente local)");
    expect(signOutUserMock).toHaveBeenCalledTimes(1);
  });

  it("shows the Sessão ativa fallback, no badge, and no invite item for claimless non-admins", async () => {
    await enterDevToken(makeToken({ sub: "user-sub" }));
    await openAvatarMenu();
    const menu = screen.getByRole("menu");
    expect(within(menu).getByText("Sessão ativa")).toBeTruthy();
    expect(screen.queryByText("Administrador")).toBeNull();
    // Invites stay admin-only (Traces does not — see visibility suite).
    expect(
      screen.queryByRole("menuitem", { name: "Convidar usuário" }),
    ).toBeNull();
    expect(
      within(menu).getByRole("menuitem", { name: "Configurações" }),
    ).toBeTruthy();
    expect(within(menu).getByRole("menuitem", { name: "Traces" })).toBeTruthy();
    expect(within(menu).getByRole("menuitem", { name: "Sair" })).toBeTruthy();
  });

  it("ACC-115: unsaved settings draft survives Sheet close/reopen without refetch", async () => {
    await enterDevToken(makeToken({ sub: "user-sub" }));

    const dialog = await openSectionViaMenu("Configurações");
    // Overlay presentation: modal dialog (role=dialog) over the vendored
    // sheet overlay, carrying the "Painel" title. (jsdom Radix does not
    // surface aria-modal; the overlay slot is the honest DOM pin.)
    expect(document.querySelector('[data-slot="sheet-overlay"]')).not.toBeNull();
    expect(within(dialog).getByText("Painel")).toBeTruthy();
    // Non-admin: no invite section exists in the Sheet.
    expect(document.getElementById("panel-invites-toggle")).toBeNull();

    const settingsToggle = document.getElementById(
      "panel-settings-toggle",
    ) as HTMLElement;
    // Focus-after-open (rAF): lands on the section toggle, not the
    // Dialog's own autofocus target.
    await waitFor(() => {
      expect(document.activeElement).toBe(settingsToggle);
    });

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

    const reopened = await openSectionViaMenu("Configurações");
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

  it("ACC-115: Traces menuitem lands focus on the traces toggle (mapping pin)", async () => {
    await enterDevToken(makeToken({ sub: "user-sub" }));
    const dialog = await openSectionViaMenu("Traces");
    // Selecting a menuitem also closes the controlled menu.
    expect(screen.queryByRole("menu")).toBeNull();
    // SheetDescription wires the dialog's accessible description.
    const describedBy = dialog.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();
    expect(
      document.getElementById(describedBy ?? "")?.textContent,
    ).toBe("Painel do usuário");
    const tracesToggle = document.getElementById(
      "panel-traces-toggle",
    ) as HTMLElement;
    await waitFor(() => {
      expect(document.activeElement).toBe(tracesToggle);
    });
  });

  it("ACC-115: Convidar menuitem lands focus on the invites toggle (admin mapping pin)", async () => {
    await enterDevToken(ADMIN_TOKEN());
    await openSectionViaMenu("Convidar usuário");
    expect(screen.queryByRole("menu")).toBeNull();
    const invitesToggle = document.getElementById(
      "panel-invites-toggle",
    ) as HTMLElement;
    await waitFor(() => {
      expect(document.activeElement).toBe(invitesToggle);
    });
  });

  it("ACC-115: menuitem picked while the Sheet is already open refocuses its toggle", async () => {
    await enterDevToken(makeToken({ sub: "user-sub" }));
    // Retain the trigger node: while the modal Sheet is open Radix
    // marks the background aria-hidden, so role queries no longer
    // surface it (fireEvent on the retained node still drives it).
    const trigger = screen.getByRole("button", { name: /Sessão ativa|@/ });
    await openSectionViaMenu("Configurações");
    const settingsToggle = document.getElementById(
      "panel-settings-toggle",
    ) as HTMLElement;
    await waitFor(() => {
      expect(document.activeElement).toBe(settingsToggle);
    });

    // Sheet already open (sheetOpen=true branch): picking Traces from
    // the avatar menu must move focus to the traces toggle without
    // closing/reopening the Sheet.
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    expect(trigger.getAttribute("aria-expanded")).toBe("true");
    fireEvent.click(await screen.findByRole("menuitem", { name: "Traces" }));
    expect(await screen.findByRole("dialog")).toBeTruthy();
    const tracesToggle = document.getElementById(
      "panel-traces-toggle",
    ) as HTMLElement;
    await waitFor(() => {
      expect(document.activeElement).toBe(tracesToggle);
    });
  });

  it("ACC-115: invite draft survives Sheet close/reopen (admin)", async () => {
    await enterDevToken(ADMIN_TOKEN());

    await openSectionViaMenu("Convidar usuário");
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

    await openSectionViaMenu("Convidar usuário");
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

  it("ACC-115: traces persist across Sheet close/reopen without refetch", async () => {
    loadOwnTracesMock.mockResolvedValue({
      traces: [
        {
          task_id: "task-trace-1",
          user_id: "user-sub",
          created_at: "2026-12-13T10:00:00+00:00",
          status: "completed",
          cap_usdc: 0.05,
          spend_total_usdc: 0.01,
          commits: [],
          blocked: [],
        },
      ],
      count: 1,
      limit: 20,
      user_id: "user-sub",
    });
    await enterDevToken(makeToken({ sub: "user-sub" }));
    // Fetch-on-login once: the lifted hook auto-loads at mount, before
    // the Sheet is ever opened.
    await waitFor(() => {
      expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
    });

    await openSectionViaMenu("Traces");
    fireEvent.click(
      document.getElementById("panel-traces-toggle") as HTMLElement,
    );
    expect(await screen.findByText("task-trace-1")).toBeTruthy();

    await closeSheetWithEscape();

    await openSectionViaMenu("Traces");
    fireEvent.click(
      document.getElementById("panel-traces-toggle") as HTMLElement,
    );
    expect(await screen.findByText("task-trace-1")).toBeTruthy();
    expect(loadOwnTracesMock).toHaveBeenCalledTimes(1);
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
