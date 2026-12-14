// @vitest-environment jsdom
// SettingsPanel spend-cap copy + save regression (Plan 58 §D4/§D7):
// label resolves by "Gasto por tarefa (USDC)", exact helper rendered,
// the old per-message wording absent, and a mocked saveSettings
// receives the dirty-only patch and adopts the full echo.
// Settings-load legs (Plan 62 §6.5, ACC-087+ proposal): mount loads the
// stored settings into all four fields, the form stays disabled until
// the load settles, a non-401 failure shows the honest copy and blocks
// saving, and a 401 routes through onError (session expired).

import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SettingsPanel from "./SettingsPanel";
import type { SettingsPayload } from "../types";

vi.mock("../apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../apiClient")>();
  return { ...actual, saveSettings: vi.fn(), loadSettings: vi.fn() };
});

import { ApiError, loadSettings, saveSettings } from "../apiClient";

const saveSettingsMock = vi.mocked(saveSettings);
const loadSettingsMock = vi.mocked(loadSettings);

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
  loadSettingsMock.mockResolvedValue(ECHO);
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
    // Load settles first (Plan 62 §6.5): the form enables only then.
    await waitFor(() => {
      const saveButton = screen.getByRole("button", { name: "Salvar" });
      expect(saveButton).toHaveProperty("disabled", false);
    });
    const spendInput = screen.getByLabelText("Gasto por tarefa (USDC)");
    // The load already adopted "0.25"; edit to a different value so the
    // field goes dirty (a same-value change event is swallowed).
    fireEvent.change(spendInput, { target: { value: "0.75" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar" }));

    expect(await screen.findByText("Configurações salvas")).toBeTruthy();
    expect(saveSettingsMock).toHaveBeenCalledTimes(1);
    expect(saveSettingsMock).toHaveBeenCalledWith("test-token", {
      per_turn_spending_usdc: 0.75,
    });
    // Echo adoption: postal input takes the server echo value, and the
    // spend input shows the adopted echo value.
    const postalInput = screen.getByLabelText("CEP");
    expect(postalInput).toHaveProperty("value", "01310100");
    expect(spendInput).toHaveProperty("value", "0.25");
  });
});

// --- Settings load (Plan 62 §6.5): load-on-login adoption + R1 guards ---

const STORED: SettingsPayload = {
  postal_code: "01310-000",
  shipping_method: "express",
  customer_profile: { first_purchase: ["libre_store", "mara_stores"] },
  per_turn_spending_usdc: 0.03,
};

const LOAD_FAILURE_COPY =
  "Não foi possível carregar suas configurações. Saia e entre novamente para tentar outra vez.";

function saveButton(): HTMLButtonElement {
  return screen.getByRole("button", { name: "Salvar" }) as HTMLButtonElement;
}

async function awaitLoaded(): Promise<void> {
  await waitFor(() => {
    expect(saveButton().disabled).toBe(false);
  });
}

function checkbox(label: string): HTMLInputElement {
  return screen.getByLabelText(label) as HTMLInputElement;
}

describe("SettingsPanel load-on-login (Plan 62 §6.5)", () => {
  it("populates all four fields from the loaded payload", async () => {
    loadSettingsMock.mockResolvedValue(STORED);
    renderSettings();
    await awaitLoaded();

    expect(loadSettingsMock).toHaveBeenCalledWith("test-token");
    expect(screen.getByLabelText("Gasto por tarefa (USDC)")).toHaveProperty(
      "value",
      "0.03",
    );
    expect(screen.getByLabelText("CEP")).toHaveProperty(
      "value",
      "01310-000",
    );
    expect(screen.getByLabelText("Forma de entrega")).toHaveProperty(
      "value",
      "express",
    );
    expect(checkbox("TiendaLibre").checked).toBe(true);
    expect(checkbox("LojasMara").checked).toBe(true);
    expect(checkbox("ChinaStore").checked).toBe(false);
  });

  it("renders a loaded zero cap as 0, never blank", async () => {
    loadSettingsMock.mockResolvedValue({ ...STORED, per_turn_spending_usdc: 0 });
    renderSettings();
    await awaitLoaded();
    expect(screen.getByLabelText("Gasto por tarefa (USDC)")).toHaveProperty(
      "value",
      "0",
    );
  });

  it("checkbox toggle after load preserves previously stored stores", async () => {
    loadSettingsMock.mockResolvedValue(STORED);
    renderSettings();
    await awaitLoaded();

    fireEvent.click(checkbox("ChinaStore"));
    fireEvent.click(saveButton());

    expect(await screen.findByText("Configurações salvas")).toBeTruthy();
    expect(saveSettingsMock).toHaveBeenCalledTimes(1);
    expect(saveSettingsMock).toHaveBeenCalledWith("test-token", {
      customer_profile: {
        first_purchase: ["libre_store", "mara_stores", "china_store"],
      },
    });
  });

  it("keeps every control disabled while the load is pending", async () => {
    loadSettingsMock.mockReturnValue(new Promise<SettingsPayload>(() => {}));
    renderSettings();

    const spendInput = screen.getByLabelText(
      "Gasto por tarefa (USDC)",
    ) as HTMLInputElement;
    const postalInput = screen.getByLabelText("CEP") as HTMLInputElement;
    const shippingSelect = screen.getByLabelText(
      "Forma de entrega",
    ) as HTMLSelectElement;
    expect(spendInput.disabled).toBe(true);
    expect(postalInput.disabled).toBe(true);
    expect(shippingSelect.disabled).toBe(true);
    expect(checkbox("ChinaStore").disabled).toBe(true);
    expect(
      screen.getByRole("button", { name: "Limpar CEP" }),
    ).toHaveProperty("disabled", true);
    expect(
      screen.getByRole("button", { name: "Limpar forma de entrega" }),
    ).toHaveProperty("disabled", true);
    expect(saveButton().disabled).toBe(true);

    fireEvent.click(saveButton());
    expect(saveSettingsMock).not.toHaveBeenCalled();
  });

  it("non-401 load failure shows the honest copy and blocks saving", async () => {
    loadSettingsMock.mockRejectedValue(new ApiError(500));
    const { onError } = renderSettings();

    expect(await screen.findByText(LOAD_FAILURE_COPY)).toBeTruthy();
    expect(saveButton().disabled).toBe(true);
    expect(
      (screen.getByLabelText("Gasto por tarefa (USDC)") as HTMLInputElement)
        .disabled,
    ).toBe(true);

    fireEvent.click(saveButton());
    expect(saveSettingsMock).not.toHaveBeenCalled();
    expect(onError).not.toHaveBeenCalled();
  });

  it("401 load failure routes through onError with the ApiError", async () => {
    loadSettingsMock.mockRejectedValue(new ApiError(401));
    const { onError } = renderSettings();

    await waitFor(() => {
      expect(onError).toHaveBeenCalledTimes(1);
    });
    const error = onError.mock.calls[0][0] as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(401);
    expect(saveButton().disabled).toBe(true);
    expect(saveSettingsMock).not.toHaveBeenCalled();
  });
});
