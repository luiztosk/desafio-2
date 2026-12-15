// Settings panel (Plan 30 §2.3, gap G1 option b): dirty-fields-only saves.
// The save body contains only fields edited since the last adopted echo, so
// partial merge on the server preserves stored values this UI never saw.
// On success the PUT echo is adopted as the new panel state (all fields).
// On any error the dirty state and user input are kept; never claim saved.
// Load-on-login (Plan 62 §6.5): the panel GETs the stored settings on
// mount/resetEpoch and adopts them; until the load settles every
// control is disabled, so a blank form can never be saved over stored
// values (the profile whole-replace clobber, Plan 62 §1.4).
//
// Plan 78 P2-3 (ACC-115, state-persistence law §7.1): all panel state
// lives in useSettingsState, owned ABOVE the Sheet by AccountSheet, so
// closing/reopening the Sheet never resets dirty drafts or refetches.
// SettingsPanel itself is a controlled presentational component.

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, loadSettings, loadTools, saveSettings } from "../apiClient";
import type {
  SettingsPatch,
  SettingsPayload,
  ShippingMethod,
  ToolInfo,
} from "../types";

// Catalog store ids (packages/sim-data catalog) -> display names verbatim.
const STORE_OPTIONS: { id: string; displayName: string }[] = [
  { id: "china_store", displayName: "ChinaStore" },
  { id: "libre_store", displayName: "TiendaLibre" },
  { id: "mara_stores", displayName: "LojasMara" },
];

const SHIPPING_OPTIONS: { value: ShippingMethod; label: string }[] = [
  { value: "pickup", label: "Retirar na loja" },
  { value: "standard", label: "Padrão" },
  { value: "express", label: "Expressa" },
];

function extractFirstPurchase(profile: Record<string, unknown>): string[] {
  const raw = profile.first_purchase;
  if (!Array.isArray(raw)) {
    return [];
  }
  const known = STORE_OPTIONS.map((store) => store.id);
  return raw.filter(
    (value): value is string =>
      typeof value === "string" && known.includes(value),
  );
}

interface UseSettingsStateArgs {
  token: string;
  /** Refresh the ID token at save time (App-owned, §D6); optional. */
  resolveToken?: () => Promise<string>;
  /** Bump on every token change: resets dirty flags and echo state (§8 ACC-061 leg). */
  resetEpoch: number;
  onError: (error: ApiError) => void;
}

export function useSettingsState({
  token,
  resolveToken,
  resetEpoch,
  onError,
}: UseSettingsStateArgs) {
  const [spendInput, setSpendInput] = useState("");
  const [postalInput, setPostalInput] = useState("");
  const [shippingInput, setShippingInput] = useState("");
  const [firstPurchase, setFirstPurchase] = useState<string[]>([]);
  const [spendDirty, setSpendDirty] = useState(false);
  const [postalDirty, setPostalDirty] = useState(false);
  const [shippingDirty, setShippingDirty] = useState(false);
  const [profileDirty, setProfileDirty] = useState(false);
  const [postalCleared, setPostalCleared] = useState(false);
  const [shippingCleared, setShippingCleared] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedMessage, setSavedMessage] = useState<string | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [loadState, setLoadState] = useState<"loading" | "loaded" | "failed">(
    "loading",
  );
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [disabledTools, setDisabledTools] = useState<string[]>([]);
  const [toolsSaving, setToolsSaving] = useState(false);

  const onlyStrings = (values: readonly unknown[]): string[] =>
    values.filter((id): id is string => typeof id === "string");

  // Token resolved like the save path (§D6): refresh when present/
  // non-empty, fall back to the held token prop on any failure; the
  // caller's attempt decides auth below.
  const usableToken = async (): Promise<string> => {
    let tokenToUse = token;
    if (resolveToken) {
      try {
        const fresh = await resolveToken();
        if (fresh) {
          tokenToUse = fresh;
        }
      } catch {
        // Keep the held token; the caller's attempt decides auth below.
      }
    }
    return tokenToUse;
  };

  const adoptEcho = (echo: SettingsPayload) => {
    setSpendInput(String(echo.per_turn_spending_usdc));
    setPostalInput(echo.postal_code ?? "");
    setShippingInput(echo.shipping_method ?? "");
    setFirstPurchase(extractFirstPurchase(echo.customer_profile));
    setSpendDirty(false);
    setPostalDirty(false);
    setShippingDirty(false);
    setProfileDirty(false);
    setPostalCleared(false);
    setShippingCleared(false);
    // Plan 80 §B.7.7: a present string-array echo wins; an absent field
    // keeps the current list (optimistic toggle / legacy fixtures).
    if (Array.isArray(echo.disabled_tools)) {
      setDisabledTools(onlyStrings(echo.disabled_tools));
    }
  };

  // Load on mount/every login (Plan 62 §6.5). Deliberately keyed on
  // [resetEpoch] only: App recreates token/resolveToken per render, and
  // re-login (not a same-account refresh) is what bumps the epoch. The
  // cleanup flag discards stale responses after an epoch change.
  useEffect(() => {
    let cancelled = false;
    setSpendInput("");
    setPostalInput("");
    setShippingInput("");
    setFirstPurchase([]);
    setSpendDirty(false);
    setPostalDirty(false);
    setShippingDirty(false);
    setProfileDirty(false);
    setPostalCleared(false);
    setShippingCleared(false);
    setTools([]);
    setDisabledTools([]);
    setToolsSaving(false);
    setSavedMessage(null);
    setLocalError(null);
    setLoadState("loading");
    void (async () => {
      try {
        const tokenToUse = await usableToken();
        const [payload, toolList] = await Promise.all([
          loadSettings(tokenToUse),
          loadTools(tokenToUse),
        ]);
        if (cancelled) {
          return;
        }
        const catalog = Array.isArray(toolList) ? toolList : [];
        setTools(catalog);
        adoptEcho(payload);
        if (!Array.isArray(payload?.disabled_tools)) {
          setDisabledTools(
            catalog.filter((tool) => !tool.enabled).map((tool) => tool.id),
          );
        }
        setLoadState("loaded");
      } catch (caught) {
        if (cancelled) {
          return;
        }
        setLoadState("failed");
        const error = caught instanceof ApiError ? caught : new ApiError(0);
        if (error.status === 401) {
          // Session expired: App routes to sign-in (existing §D6 path).
          onError(error);
        } else {
          setLocalError(
            "Não foi possível carregar suas configurações. Saia e entre novamente para tentar outra vez.",
          );
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [resetEpoch]);

  const toggleStore = (storeId: string, checked: boolean) => {
    setFirstPurchase((prev) =>
      checked ? [...prev, storeId] : prev.filter((id) => id !== storeId),
    );
    setProfileDirty(true);
    setSavedMessage(null);
  };

  const clearPostal = () => {
    setPostalInput("");
    setPostalCleared(true);
    setPostalDirty(true);
    setSavedMessage(null);
  };

  const clearShipping = () => {
    setShippingInput("");
    setShippingCleared(true);
    setShippingDirty(true);
    setSavedMessage(null);
  };

  const toggleTool = async (toolId: string) => {
    // Sequential only (Plan 80 §B.7.7.5): a second flip waits for the
    // first to settle; controls are disabled while toolsSaving.
    if (toolsSaving || loadState !== "loaded") {
      return;
    }
    const previous = disabledTools;
    const flipped = previous.includes(toolId)
      ? previous.filter((id) => id !== toolId)
      : [...previous, toolId];
    const catalogOrder = tools.map((tool) => tool.id);
    const ordered = [
      ...catalogOrder.filter((id) => flipped.includes(id)),
      ...flipped.filter((id) => !catalogOrder.includes(id)),
    ];
    // Optimistic flip, then an immediate save with only this key.
    setDisabledTools(ordered);
    setSavedMessage(null);
    setToolsSaving(true);
    try {
      const tokenToUse = await usableToken();
      const echo = await saveSettings(tokenToUse, {
        disabled_tools: ordered,
      });
      // Present echo wins; absent echo keeps the optimistic list.
      // Other dirty fields are untouched (no adoptEcho here).
      if (Array.isArray(echo?.disabled_tools)) {
        setDisabledTools(onlyStrings(echo.disabled_tools));
      }
    } catch (caught) {
      // Rollback + existing onError path, exactly like handleSave:
      // never claim saved, no localError.
      setDisabledTools(previous);
      onError(caught instanceof ApiError ? caught : new ApiError(0));
    } finally {
      setToolsSaving(false);
    }
  };

  const handleSave = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    // R1 guard (Plan 62 §6.5): never submit a not-yet-loaded form —
    // the controls are disabled in this state, and this early return
    // keeps the invariant even if a submit slips through.
    if (loadState !== "loaded") {
      return;
    }
    setSavedMessage(null);
    setLocalError(null);

    const patch: SettingsPatch = {};

    if (spendDirty) {
      const trimmed = spendInput.trim();
      if (trimmed !== "") {
        // Input parsing only: the spend is sent as a real JSON number (§1.3).
        const value = Number(trimmed);
        if (!Number.isFinite(value) || value < 0) {
          setLocalError(
            "Valor de gasto inválido. Use um número maior ou igual a zero.",
          );
          return;
        }
        patch.per_turn_spending_usdc = value;
      }
      // Empty spend input = untouched: omit the field entirely (§2.3).
    }

    if (postalDirty) {
      patch.postal_code = postalCleared ? null : postalInput;
    }

    if (shippingDirty) {
      if (shippingCleared) {
        patch.shipping_method = null;
      } else if (shippingInput !== "") {
        patch.shipping_method = shippingInput as ShippingMethod;
      }
      // Placeholder re-selected = unchanged: omit the field.
    }

    if (profileDirty) {
      patch.customer_profile = { first_purchase: [...firstPurchase] };
    }

    if (Object.keys(patch).length === 0) {
      setLocalError("Nenhuma alteração para salvar.");
      return;
    }

    setSaving(true);
    try {
      const tokenToUse = await usableToken();
      const echo = await saveSettings(tokenToUse, patch);
      adoptEcho(echo);
      setSavedMessage("Configurações salvas");
    } catch (caught) {
      // Keep dirty state and user input; the banner never claims saved (§2.4).
      onError(caught instanceof ApiError ? caught : new ApiError(0));
    } finally {
      setSaving(false);
    }
  };

  return {
    spendInput,
    setSpendInput,
    postalInput,
    setPostalInput,
    shippingInput,
    setShippingInput,
    firstPurchase,
    setSpendDirty,
    setPostalDirty,
    setShippingDirty,
    postalCleared,
    setPostalCleared,
    shippingCleared,
    setShippingCleared,
    saving,
    savedMessage,
    setSavedMessage,
    localError,
    loadState,
    tools,
    disabledTools,
    toolsSaving,
    toggleTool,
    toggleStore,
    clearPostal,
    clearShipping,
    handleSave,
  };
}

type SettingsPanelState = ReturnType<typeof useSettingsState>;

interface SettingsPanelProps {
  state: SettingsPanelState;
}

export default function SettingsPanel({ state }: SettingsPanelProps) {
  // Disabled until the load settles (Plan 62 §6.5): no blank form can
  // be edited or submitted over stored values before adoptEcho runs.
  // Also disabled while a tool-toggle save is in flight (§B.7.7.5).
  const controlsDisabled = state.loadState !== "loaded" || state.toolsSaving;

  const toolRow = (tool: ToolInfo) => (
    <div key={tool.id}>
      <label htmlFor={`tool-${tool.id}`}>
        <input
          id={`tool-${tool.id}`}
          type="checkbox"
          role="switch"
          aria-label={`Ferramenta ${tool.id}`}
          checked={!state.disabledTools.includes(tool.id)}
          disabled={controlsDisabled}
          onChange={() => {
            void state.toggleTool(tool.id);
          }}
        />{" "}
        {tool.id}
        {tool.kind === "paid" && tool.price_usdc != null
          ? ` US$ ${tool.price_usdc.toFixed(2).replace(".", ",")} por uso`
          : ""}
      </label>
    </div>
  );

  return (
    <>
      <form onSubmit={state.handleSave}>
        <div className="field">
          <label htmlFor="spend-cap">Gasto por tarefa (USDC)</label>
          <input
            id="spend-cap"
            type="number"
            min="0"
            step="any"
            inputMode="decimal"
            value={state.spendInput}
            disabled={controlsDisabled}
            aria-describedby="spend-cap-help"
            onChange={(event) => {
              state.setSpendInput(event.target.value);
              state.setSpendDirty(true);
              state.setSavedMessage(null);
            }}
          />
          <p id="spend-cap-help" className="field-help">Teto de gasto por tarefa: cada mensagem sua inicia uma tarefa — o ciclo do agente até a resposta — e este valor limita o gasto de toda a tarefa. Alterações valem a partir da próxima mensagem.</p>
        </div>

        <div className="field">
          <label htmlFor="postal-code">CEP</label>{" "}
          <input
            id="postal-code"
            type="text"
            value={state.postalInput}
            disabled={controlsDisabled}
            onChange={(event) => {
              state.setPostalInput(event.target.value);
              state.setPostalCleared(false);
              state.setPostalDirty(true);
              state.setSavedMessage(null);
            }}
          />{" "}
          <button
            type="button"
            className="btn-secondary"
            onClick={state.clearPostal}
            disabled={controlsDisabled}
          >
            Limpar CEP
          </button>
          {state.postalCleared ? <p className="field-help">Será removido ao salvar.</p> : null}
        </div>

        <div className="field">
          <label htmlFor="shipping-method">Forma de entrega</label>{" "}
          <select
            id="shipping-method"
            value={state.shippingInput}
            disabled={controlsDisabled}
            onChange={(event) => {
              state.setShippingInput(event.target.value);
              state.setShippingCleared(false);
              state.setShippingDirty(true);
              state.setSavedMessage(null);
            }}
          >
            <option value="">Manter atual</option>
            {SHIPPING_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>{" "}
          <button
            type="button"
            className="btn-secondary"
            onClick={state.clearShipping}
            disabled={controlsDisabled}
          >
            Limpar forma de entrega
          </button>
          {state.shippingCleared ? <p className="field-help">Será removido ao salvar.</p> : null}
        </div>

        <fieldset className="field">
          <legend>Já comprei nesta loja</legend>
          {STORE_OPTIONS.map((store) => (
            <div key={store.id}>
              <label htmlFor={`store-${store.id}`}>
                <input
                  id={`store-${store.id}`}
                  type="checkbox"
                  checked={state.firstPurchase.includes(store.id)}
                  disabled={controlsDisabled}
                  onChange={(event) =>
                    state.toggleStore(store.id, event.target.checked)
                  }
                />{" "}
                {store.displayName}
              </label>
            </div>
          ))}
          <p className="field-help">Ao salvar, o perfil passa a ser exatamente as lojas marcadas.</p>
        </fieldset>

        <fieldset className="field">
          <legend>Ferramentas</legend>
          <h3>Gratuitas</h3>
          {state.tools.filter((tool) => tool.kind === "free").map(toolRow)}
          <h3>Pagas</h3>
          {state.tools.filter((tool) => tool.kind === "paid").map(toolRow)}
        </fieldset>

        <button
          type="submit"
          className="btn-primary"
          disabled={state.saving || controlsDisabled}
        >
          Salvar
        </button>
      </form>
      <p aria-live="polite">{state.localError ?? ""}</p>
      <p aria-live="polite">{state.savedMessage ?? ""}</p>
    </>
  );
}
