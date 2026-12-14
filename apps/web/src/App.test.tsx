// @vitest-environment jsdom
// App-level trace panel visibility (Plan 64 §D6): entering a crafted
// JWT through the dev-token shim shows the "Traces (admin)" toggle
// (collapsed) only for Admins-group claims; non-admin groups, an
// opaque token, and a JWT without groups show no trace panel at all.
// Settings load is the only apiClient call the authenticated shell
// makes on entry; it is stubbed with a full echo. The Amplify wrapper
// (lib/auth) is stubbed so importing App never touches aws-amplify.

import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SettingsPayload } from "./types";

vi.mock("./apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./apiClient")>();
  return {
    ...actual,
    loadSettings: vi.fn(),
    saveSettings: vi.fn(),
    sendChatMessage: vi.fn(),
    loadAdminTraces: vi.fn(),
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
import { loadSettings } from "./apiClient";

const loadSettingsMock = vi.mocked(loadSettings);

const ECHO: SettingsPayload = {
  postal_code: null,
  shipping_method: null,
  customer_profile: {},
  per_turn_spending_usdc: 0,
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
});

async function enterDevToken(token: string) {
  render(<App />);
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

async function expectTracePanelAbsent() {
  await waitFor(() => {
    // Plan 71 §D2 removes the "Conta" collapsible toggle (AccountPanel
    // renders directly inside the side panel); the always-present
    // Configurações toggle proves the authenticated shell mounted.
    // The side panel starts hidden, so role queries need hidden:true.
    expect(
      screen.getByRole("button", { name: "Configurações", hidden: true }),
    ).toBeTruthy();
  });
  expect(
    screen.queryByRole("button", { name: "Traces (admin)", hidden: true }),
  ).toBeNull();
  expect(screen.queryByLabelText("ID do usuário (sub)")).toBeNull();
}

describe("App trace panel visibility by claims (Plan 64 §D1/§D6)", () => {
  it("shows the collapsed Traces (admin) toggle for Admins claims", async () => {
    await enterDevToken(
      makeToken({
        sub: "admin-sub",
        email: "root@example.com",
        "cognito:groups": ["Admins"],
      }),
    );
    const toggle = await screen.findByRole("button", {
      name: "Traces (admin)",
      hidden: true,
    });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(toggle.getAttribute("aria-controls")).toBe("panel-traces-body");
    // Trace controls exist in the (hidden) panel body for admins.
    expect(screen.getByLabelText("ID do usuário (sub)")).toBeTruthy();
  });

  it("hides the trace panel for non-admin groups", async () => {
    await enterDevToken(
      makeToken({
        sub: "user-sub",
        "cognito:groups": ["Users", "Editors"],
      }),
    );
    await expectTracePanelAbsent();
    expect(document.getElementById("panel-traces-body")).toBeNull();
  });

  it("hides the trace panel for a JWT without groups", async () => {
    await enterDevToken(makeToken({ sub: "user-sub" }));
    await expectTracePanelAbsent();
  });

  it("hides the trace panel for an opaque (non-JWT) token", async () => {
    await enterDevToken("opaque-dev-token-value");
    await expectTracePanelAbsent();
    expect(document.getElementById("panel-traces-body")).toBeNull();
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
