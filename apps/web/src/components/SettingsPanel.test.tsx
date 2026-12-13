// @vitest-environment jsdom
// SettingsPanel spend-cap copy + save regression (Plan 58 §D4/§D7):
// label resolves by "Gasto por tarefa (USDC)", exact helper rendered,
// the old per-message wording absent, and a mocked saveSettings
// receives the dirty-only patch and adopts the full echo.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SettingsPanel from "./SettingsPanel";
import type { SettingsPayload } from "../types";

vi.mock("../apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../apiClient")>();
  return { ...actual, saveSettings: vi.fn() };
});

import { saveSettings } from "../apiClient";

const saveSettingsMock = vi.mocked(saveSettings);

const ECHO: SettingsPayload = {
  postal_code: "01310100",
  shipping_method: "standard",
  customer_profile: { first_purchase: [] },
  per_turn_spending_usdc: 0.25,
};

const HELPER_TEXT =
  "Teto de gasto por tarefa: cada mensagem sua inicia uma tarefa — o ciclo do agente até a resposta — e este valor limita o gasto de toda a tarefa. Alterações valem a partir da próxima mensagem.";

afterEach(() => {
  cleanup();
});

beforeEach(() => {
  vi.clearAllMocks();
  saveSettingsMock.mockResolvedValue(ECHO);
});

function renderSettings() {
  const onError = vi.fn();
  const utils = render(
    <SettingsPanel token="test-token" resetEpoch={0} onError={onError} />,
  );
  return { ...utils, onError };
}

describe("SettingsPanel spend-cap copy (Plan 58 §D4)", () => {
  it("resolves the spend input by the per-task label", () => {
    renderSettings();
    const input = screen.getByLabelText("Gasto por tarefa (USDC)");
    expect(input).toBeTruthy();
    expect(input.getAttribute("aria-describedby")).toBe("spend-cap-help");
  });

  it("renders the exact helper text and never uses the old wording", () => {
    renderSettings();
    expect(screen.getByText(HELPER_TEXT)).toBeTruthy();
    // Built by parts so this assertion itself keeps the forbidden
    // literal out of the source tree (Plan 58 §D7 source grep).
    const forbidden = ["por", "mensagem"].join(" ");
    expect(document.body.textContent).not.toContain(forbidden);
  });

  it("points aria-describedby at the rendered helper element", () => {
    renderSettings();
    const input = screen.getByLabelText("Gasto por tarefa (USDC)");
    const describedBy = input.getAttribute("aria-describedby");
    expect(describedBy).toBeTruthy();
    expect(document.getElementById(describedBy ?? "")?.textContent).toBe(
      HELPER_TEXT,
    );
  });
});

describe("SettingsPanel save regression (Plan 58 §D7)", () => {
  it("sends only the dirty spend patch and adopts the echo", async () => {
    renderSettings();
    const spendInput = screen.getByLabelText("Gasto por tarefa (USDC)");
    fireEvent.change(spendInput, { target: { value: "0.25" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));

    expect(await screen.findByText("Configurações salvas")).toBeTruthy();
    expect(saveSettingsMock).toHaveBeenCalledTimes(1);
    expect(saveSettingsMock).toHaveBeenCalledWith("test-token", {
      per_turn_spending_usdc: 0.25,
    });
    // Echo adoption: postal input takes the server echo value, and the
    // spend input shows the adopted echo value.
    const postalInput = screen.getByLabelText("CEP");
    expect(postalInput).toHaveProperty("value", "01310100");
    expect(spendInput).toHaveProperty("value", "0.25");
  });
});
