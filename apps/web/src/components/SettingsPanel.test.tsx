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
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SettingsPanel, { useSettingsState } from "./SettingsPanel";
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

// Plan 78 P2-3: the hook owns the state above the Sheet; this harness
// composes hook + presentational panel exactly as AccountSheet does.
// All behavioral assertions below are unchanged from the pre-lift suite.
function SettingsHarness(props: {
  token: string;
  resolveToken?: () => Promise<string>;
  resetEpoch: number;
  onError: (error: ApiError) => void;
}) {
  const state = useSettingsState({
    token: props.token,
    resolveToken: props.resolveToken,
    resetEpoch: props.resetEpoch,
    onError: props.onError,
  });
  return <SettingsPanel state={state} />;
}

function renderSettings() {
  const onError = vi.fn();
  const utils = render(
    <SettingsHarness token="test-token" resetEpoch={0} onError={onError} />,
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

// --- Plan 78 P2-3 extraction pins: presentational wiring through the
// lifted hook state (dirty setters, clears, adoptEcho resets), the
// [resetEpoch]-only load dep, and the saving/loadState derivations. ---

describe("SettingsPanel lifted-state wiring (Plan 78 P2-3)", () => {
  it("clearing CEP then typing a new one sends the typed value, not null", async () => {
    loadSettingsMock.mockResolvedValue(STORED);
    renderSettings();
    await awaitLoaded();

    fireEvent.click(screen.getByRole("button", { name: "Limpar CEP" }));
    expect(
      screen.getByLabelText("CEP"),
    ).toHaveProperty("value", "");
    expect(screen.getByText("Será removido ao salvar.")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("CEP"), {
      target: { value: "20040002" },
    });
    // Typing cancels the cleared flag: help disappears.
    expect(screen.queryByText("Será removido ao salvar.")).toBeNull();

    fireEvent.click(saveButton());
    expect(await screen.findByText("Configurações salvas")).toBeTruthy();
    expect(saveSettingsMock).toHaveBeenCalledWith("test-token", {
      postal_code: "20040002",
    });
  });

  it("editing the shipping method sends only the shipping patch (clear-then-select cancels the clear)", async () => {
    loadSettingsMock.mockResolvedValue(STORED);
    renderSettings();
    await awaitLoaded();

    fireEvent.click(
      screen.getByRole("button", { name: "Limpar forma de entrega" }),
    );
    expect(screen.getByLabelText("Forma de entrega")).toHaveProperty(
      "value",
      "",
    );
    expect(screen.getByText("Será removido ao salvar.")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Forma de entrega"), {
      target: { value: "pickup" },
    });
    // Selecting a method cancels the cleared flag: help disappears
    // and the patch carries the typed value, not null.
    expect(screen.queryByText("Será removido ao salvar.")).toBeNull();

    fireEvent.click(saveButton());

    expect(await screen.findByText("Configurações salvas")).toBeTruthy();
    expect(saveSettingsMock).toHaveBeenCalledTimes(1);
    expect(saveSettingsMock).toHaveBeenCalledWith("test-token", {
      shipping_method: "pickup",
    });
  });

  it("adoptEcho resets every dirty/cleared flag: an immediate re-save is a no-op", async () => {
    loadSettingsMock.mockResolvedValue(STORED);
    renderSettings();
    await awaitLoaded();

    // Dirty all four fields (clears dirty postal+shipping as null).
    fireEvent.change(screen.getByLabelText("Gasto por tarefa (USDC)"), {
      target: { value: "1.00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Limpar CEP" }));
    fireEvent.click(
      screen.getByRole("button", { name: "Limpar forma de entrega" }),
    );
    fireEvent.click(checkbox("ChinaStore"));
    expect(screen.getAllByText("Será removido ao salvar.")).toHaveLength(2);

    fireEvent.click(saveButton());
    expect(await screen.findByText("Configurações salvas")).toBeTruthy();
    expect(saveSettingsMock).toHaveBeenCalledWith("test-token", {
      per_turn_spending_usdc: 1,
      postal_code: null,
      shipping_method: null,
      customer_profile: {
        first_purchase: ["libre_store", "mara_stores", "china_store"],
      },
    });
    // Cleared flags reset by the adopted echo.
    expect(screen.queryByText("Será removido ao salvar.")).toBeNull();

    // Any dirty flag the echo failed to reset would re-send a patch.
    fireEvent.click(saveButton());
    expect(
      await screen.findByText("Nenhuma alteração para salvar."),
    ).toBeTruthy();
    expect(saveSettingsMock).toHaveBeenCalledTimes(1);
  });

  it("every edit path clears the saved message", async () => {
    renderSettings();
    await awaitLoaded();

    const saveAndShowMessage = async () => {
      fireEvent.click(saveButton());
      expect(await screen.findByText("Configurações salvas")).toBeTruthy();
    };
    const expectMessageCleared = () => {
      expect(screen.queryByText("Configurações salvas")).toBeNull();
    };

    fireEvent.change(screen.getByLabelText("Gasto por tarefa (USDC)"), {
      target: { value: "0.75" },
    });
    await saveAndShowMessage();

    fireEvent.change(screen.getByLabelText("CEP"), {
      target: { value: "20040002" },
    });
    expectMessageCleared();
    await saveAndShowMessage();

    fireEvent.change(screen.getByLabelText("Forma de entrega"), {
      target: { value: "express" },
    });
    expectMessageCleared();
    await saveAndShowMessage();

    fireEvent.change(screen.getByLabelText("Gasto por tarefa (USDC)"), {
      target: { value: "0.5" },
    });
    expectMessageCleared();
    await saveAndShowMessage();

    fireEvent.click(checkbox("ChinaStore"));
    expectMessageCleared();
    await saveAndShowMessage();

    fireEvent.click(screen.getByRole("button", { name: "Limpar CEP" }));
    expectMessageCleared();
    await saveAndShowMessage();

    fireEvent.click(
      screen.getByRole("button", { name: "Limpar forma de entrega" }),
    );
    expectMessageCleared();
  });

  it("load effect keys on resetEpoch only: token change does not refetch, epoch bump reloads and adopts", async () => {
    const onError = vi.fn();
    const resolveToken = vi.fn().mockResolvedValue("fresh-token");
    loadSettingsMock.mockResolvedValue(STORED);
    const { rerender } = render(
      <SettingsHarness token="test-token" resetEpoch={0} onError={onError} />,
    );
    await awaitLoaded();
    expect(loadSettingsMock).toHaveBeenCalledTimes(1);
    expect(loadSettingsMock).toHaveBeenCalledWith("test-token");

    fireEvent.change(screen.getByLabelText("Gasto por tarefa (USDC)"), {
      target: { value: "9.99" },
    });

    // Same epoch, new token + resolveToken identity: no refetch, and
    // the dirty draft survives (deliberately [resetEpoch]-only deps).
    rerender(
      <SettingsHarness
        token="other-token"
        resolveToken={resolveToken}
        resetEpoch={0}
        onError={onError}
      />,
    );
    await act(async () => {});
    expect(loadSettingsMock).toHaveBeenCalledTimes(1);
    expect(screen.getByLabelText("Gasto por tarefa (USDC)")).toHaveProperty(
      "value",
      "9.99",
    );

    // Epoch bump: reload through resolveToken and adopt the new echo.
    loadSettingsMock.mockResolvedValue({
      ...STORED,
      per_turn_spending_usdc: 2.5,
      postal_code: "99999000",
    });
    rerender(
      <SettingsHarness
        token="other-token"
        resolveToken={resolveToken}
        resetEpoch={1}
        onError={onError}
      />,
    );
    await waitFor(() => {
      expect(loadSettingsMock).toHaveBeenCalledTimes(2);
    });
    expect(loadSettingsMock).toHaveBeenLastCalledWith("fresh-token");
    await awaitLoaded();
    expect(screen.getByLabelText("Gasto por tarefa (USDC)")).toHaveProperty(
      "value",
      "2.5",
    );
    expect(screen.getByLabelText("CEP")).toHaveProperty("value", "99999000");
  });

  it("disables Salvar while a save is in flight (saving derivation)", async () => {
    renderSettings();
    await awaitLoaded();

    let resolveSave: (value: SettingsPayload) => void = () => {};
    saveSettingsMock.mockReturnValue(
      new Promise<SettingsPayload>((resolve) => {
        resolveSave = resolve;
      }),
    );
    fireEvent.change(screen.getByLabelText("Gasto por tarefa (USDC)"), {
      target: { value: "0.75" },
    });
    fireEvent.click(saveButton());

    await waitFor(() => {
      expect(saveButton().disabled).toBe(true);
    });
    await act(async () => {
      resolveSave(ECHO);
    });
    expect(await screen.findByText("Configurações salvas")).toBeTruthy();
    expect(saveButton().disabled).toBe(false);
  });

  it("handleSave guard: a bypassed submit while loading saves nothing and shows no no-change error", async () => {
    loadSettingsMock.mockReturnValue(new Promise<SettingsPayload>(() => {}));
    const { container } = renderSettings();

    const form = container.querySelector("form");
    expect(form).not.toBeNull();
    fireEvent.submit(form as HTMLFormElement);

    expect(saveSettingsMock).not.toHaveBeenCalled();
    expect(
      screen.queryByText("Nenhuma alteração para salvar."),
    ).toBeNull();
  });
});
