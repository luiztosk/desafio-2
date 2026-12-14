// Admin trace panel (Plan 64 §D1–§D4): cosmetic gate only — App renders
// this solely for signed-in admins; the backend 401/403 is the truth.
// No fetch on mount: only an explicit Buscar submit loads traces.
// Outcomes use fixed pt-BR copy; raw server JSON never renders here.
// This component never logs user_id or token values (no console calls).

import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiError, loadAdminTraces } from "../apiClient";
import { BlockedList, CommitList } from "./OutcomeEntries";
import type { TraceRecordView } from "../types";

interface TracePanelProps {
  token: string;
  /** Refresh the ID token at fetch time (App-owned, §D6); optional. */
  resolveToken?: () => Promise<string>;
  /** App-level error routing: 401 expires the session (§D6). */
  onError: (error: ApiError) => void;
}

const GENERIC_ERROR = "Algo deu errado. Tente novamente.";
const USER_ID_ERROR = "Informe o ID do usuário.";
const LIMIT_ERROR =
  "Limite inválido. Use um número inteiro entre 1 e 100.";

function TraceRow({ trace }: { trace: TraceRecordView }) {
  const commits = trace.commits ?? [];
  const blocked = trace.blocked ?? [];
  return (
    <li className="trace-row">
      <div>{trace.created_at}</div>
      <span className="status-badge">{trace.status}</span>
      <div>Teto: {String(trace.cap_usdc)} USDC</div>
      <div>Gasto: {String(trace.spend_total_usdc)} USDC</div>
      <small className="task-id">{trace.task_id}</small>
      <CommitList commits={commits} />
      <BlockedList entries={blocked} />
    </li>
  );
}

export default function TracePanel({
  token,
  resolveToken,
  onError,
}: TracePanelProps) {
  const [userIdInput, setUserIdInput] = useState("");
  const [limitInput, setLimitInput] = useState("20");
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const [traces, setTraces] = useState<TraceRecordView[] | null>(null);
  const [userIdError, setUserIdError] = useState<string | null>(null);
  const [limitError, setLimitError] = useState<string | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submittingRef.current) {
      return;
    }
    // A stale result list is cleared on a new submit attempt (§D2).
    setTraces(null);
    setUserIdError(null);
    setLimitError(null);
    setPanelError(null);

    const trimmedUserId = userIdInput.trim();
    if (trimmedUserId === "") {
      setUserIdError(USER_ID_ERROR);
      return;
    }
    const trimmedLimit = limitInput.trim();
    if (!/^-?\d+$/.test(trimmedLimit)) {
      setLimitError(LIMIT_ERROR);
      return;
    }
    const parsedLimit = Number.parseInt(trimmedLimit, 10);
    if (parsedLimit < 1 || parsedLimit > 100) {
      setLimitError(LIMIT_ERROR);
      return;
    }

    submittingRef.current = true;
    setSubmitting(true);
    try {
      // Token resolution mirrors SettingsPanel: prefer a non-empty
      // fresh resolveToken() result, swallow its rejection, and fall
      // back to the held token prop.
      let tokenToUse = token;
      if (resolveToken) {
        try {
          const fresh = await resolveToken();
          if (fresh) {
            tokenToUse = fresh;
          }
        } catch {
          // Keep the held token; the fetch attempt decides auth below.
        }
      }
      const response = await loadAdminTraces(tokenToUse, {
        user_id: trimmedUserId,
        limit: parsedLimit,
      });
      setTraces(response.traces);
    } catch (caught) {
      const apiError =
        caught instanceof ApiError ? caught : new ApiError(0);
      if (apiError.status === 401) {
        // Session-expired flow lives in App (§D6); no local copy.
        onError(apiError);
        return;
      }
      if (apiError.status === 403) {
        setPanelError("Apenas administradores");
        return;
      }
      if (apiError.status === 422) {
        const fields = apiError.fields ?? [];
        const text =
          fields.length > 0
            ? `Dados inválidos: ${fields.join(", ")}.`
            : "Dados inválidos.";
        if (fields.includes("user_id")) {
          setUserIdError(text);
        } else if (fields.includes("limit")) {
          setLimitError(text);
        } else {
          setPanelError(text);
        }
        return;
      }
      setPanelError(GENERIC_ERROR);
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  return (
    <>
      <form onSubmit={handleSubmit} noValidate>
        <div className="field">
          <label htmlFor="trace-user-id">ID do usuário (sub)</label>{" "}
          <input
            id="trace-user-id"
            type="text"
            autoComplete="off"
            value={userIdInput}
            aria-invalid={userIdError !== null ? true : undefined}
            aria-describedby={
              userIdError !== null ? "trace-user-id-error" : undefined
            }
            onChange={(event) => {
              setUserIdInput(event.target.value);
              setUserIdError(null);
            }}
          />
        </div>
        <div className="field">
          <label htmlFor="trace-limit">Limite</label>{" "}
          <input
            id="trace-limit"
            type="number"
            min="1"
            max="100"
            step="1"
            inputMode="numeric"
            value={limitInput}
            aria-invalid={limitError !== null ? true : undefined}
            aria-describedby={
              limitError !== null ? "trace-limit-error" : undefined
            }
            onChange={(event) => {
              setLimitInput(event.target.value);
              setLimitError(null);
            }}
          />
        </div>
        <button
          type="submit"
          className="btn-primary"
          disabled={submitting}
        >
          Buscar
        </button>
      </form>
      <div aria-live="polite">
        {userIdError !== null ? (
          <p id="trace-user-id-error" role="alert">
            {userIdError}
          </p>
        ) : null}
        {limitError !== null ? (
          <p id="trace-limit-error" role="alert">
            {limitError}
          </p>
        ) : null}
        {panelError !== null ? (
          <p id="trace-panel-error" role="alert">
            {panelError}
          </p>
        ) : null}
      </div>
      {traces !== null ? (
        traces.length === 0 ? (
          <p>Nenhum trace encontrado</p>
        ) : (
          <ul className="trace-list">
            {traces.map((trace) => (
              <TraceRow
                key={`${trace.task_id}-${trace.created_at}`}
                trace={trace}
              />
            ))}
          </ul>
        )
      ) : null}
    </>
  );
}
