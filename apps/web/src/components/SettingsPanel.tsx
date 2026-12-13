// Settings panel (Plan 30 §2.3, gap G1 option b): dirty-fields-only saves.
// The save body contains only fields edited since the last adopted echo, so
// partial merge on the server preserves stored values this UI never saw.
// On success the PUT echo is adopted as the new panel state (all fields).
// On any error the dirty state and user input are kept; never claim saved.

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, saveSettings } from "../apiClient";
import type { SettingsPatch, SettingsPayload, ShippingMethod } from "../types";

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

interface SettingsPanelProps {
  token: string;
  /** Refresh the ID token at save time (App-owned, §D6); optional. */
  resolveToken?: () => Promise<string>;
  /** Bump on every token change: resets dirty flags and echo state (§8 ACC-061 leg). */
  resetEpoch: number;
  onError: (error: ApiError) => void;
}

export default function SettingsPanel({
  token,
  resolveToken,
  resetEpoch,
  onError,
}: SettingsPanelProps) {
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

  useEffect(() => {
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
    setSavedMessage(null);
    setLocalError(null);
  }, [resetEpoch]);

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
  };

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

  const handleSave = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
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
      // Refresh at send time (§D6): prefer the App-resolved token and
      // fall back to the held token prop when refresh yields nothing.
      let tokenToUse = token;
      if (resolveToken) {
        try {
          const fresh = await resolveToken();
          if (fresh) {
            tokenToUse = fresh;
          }
        } catch {
          // Keep the held token; the save attempt decides auth below.
        }
      }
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

  return (
    <>
      <form onSubmit={handleSave}>
        <div className="field">
          <label htmlFor="spend-cap">Gasto por tarefa (USDC)</label>
          <input
            id="spend-cap"
            type="number"
            min="0"
            step="any"
            inputMode="decimal"
            value={spendInput}
            aria-describedby="spend-cap-help"
            onChange={(event) => {
              setSpendInput(event.target.value);
              setSpendDirty(true);
              setSavedMessage(null);
            }}
          />
          <p id="spend-cap-help" className="field-help">Teto de gasto por tarefa: cada mensagem sua inicia uma tarefa — o ciclo do agente até a resposta — e este valor limita o gasto de toda a tarefa. Alterações valem a partir da próxima mensagem.</p>
        </div>

        <div className="field">
          <label htmlFor="postal-code">CEP</label>{" "}
          <input
            id="postal-code"
            type="text"
            value={postalInput}
            onChange={(event) => {
              setPostalInput(event.target.value);
              setPostalCleared(false);
              setPostalDirty(true);
              setSavedMessage(null);
            }}
          />{" "}
          <button type="button" className="btn-secondary" onClick={clearPostal}>
            Limpar CEP
          </button>
          {postalCleared ? <p className="field-help">Será removido ao salvar.</p> : null}
        </div>

        <div className="field">
          <label htmlFor="shipping-method">Forma de entrega</label>{" "}
          <select
            id="shipping-method"
            value={shippingInput}
            onChange={(event) => {
              setShippingInput(event.target.value);
              setShippingCleared(false);
              setShippingDirty(true);
              setSavedMessage(null);
            }}
          >
            <option value="">Manter atual</option>
            {SHIPPING_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>{" "}
          <button type="button" className="btn-secondary" onClick={clearShipping}>
            Limpar forma de entrega
          </button>
          {shippingCleared ? <p className="field-help">Será removido ao salvar.</p> : null}
        </div>

        <fieldset className="field">
          <legend>Já comprei nesta loja</legend>
          {STORE_OPTIONS.map((store) => (
            <div key={store.id}>
              <label htmlFor={`store-${store.id}`}>
                <input
                  id={`store-${store.id}`}
                  type="checkbox"
                  checked={firstPurchase.includes(store.id)}
                  onChange={(event) =>
                    toggleStore(store.id, event.target.checked)
                  }
                />{" "}
                {store.displayName}
              </label>
            </div>
          ))}
          <p className="field-help">Ao salvar, o perfil passa a ser exatamente as lojas marcadas.</p>
        </fieldset>

        <button type="submit" className="btn-primary" disabled={saving}>
          Salvar
        </button>
      </form>
      <p aria-live="polite">{localError ?? ""}</p>
      <p aria-live="polite">{savedMessage ?? ""}</p>
    </>
  );
}
