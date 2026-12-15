// Own-traces panel (Plan 69 §D-F): auto-loads the signed-in user's
// traces on mount (scope comes from the token sub server-side), with a
// manual "Atualizar" refresh. There are no user/limit inputs anymore.
// A fresh non-empty resolveToken() result wins (Plan 64 §D1 pattern);
// on rejection/empty the held token prop is used. Rows render verbatim;
// the per-row user_id is deliberately not rendered.
//
// Plan 78 P2-3 (ACC-115, state-persistence law §7.1): fetched traces
// live in useTracesState, owned ABOVE the Sheet by AccountSheet, so
// closing/reopening the Sheet never refetches. TracePanel itself is a
// controlled presentational component.

import { useEffect, useRef, useState } from "react";
import { ApiError, loadOwnTraces } from "../apiClient";
import type { TraceRecordView } from "../types";

interface UseTracesStateArgs {
  token: string;
  resolveToken?: () => Promise<string>;
  onError: (error: ApiError) => void;
}

const GENERIC_ERROR = "Algo deu errado. Tente novamente.";

function TraceRow({ trace }: { trace: TraceRecordView }) {
  return (
    <div className="trace-row">
      <div className="trace-row-head">
        <span className="task-id mono">{trace.task_id}</span>
        <span className="trace-created mono">{trace.created_at}</span>
        <span className="status-badge">{trace.status}</span>
        <span className="trace-cap mono">Teto: {trace.cap_usdc} USDC</span>
        <span className="trace-spend mono">Gasto: {trace.spend_total_usdc} USDC</span>
      </div>
      {trace.commits.length > 0 ? (
        <ul className="commit-list">
          {trace.commits.map((commit, index) => (
            <li key={index} className="commit-chip">
              <span>Loja: {commit.store}</span>
              <span>Produto: {commit.product_id}</span>
              <span>Cupom: {commit.coupon_code ?? "sem cupom"}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {trace.blocked.length > 0 ? (
        <ul className="blocked-list">
          {trace.blocked.map((entry, index) => (
            <li key={index} className="blocked-row mono">
              {Object.entries(entry).map(([key, value]) => (
                <span key={key} className="blocked-field">
                  {key}: {String(value)}
                </span>
              ))}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function useTracesState({ token, resolveToken, onError }: UseTracesStateArgs) {
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const [traces, setTraces] = useState<TraceRecordView[] | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  const loadTraces = async () => {
    if (submittingRef.current) {
      return;
    }
    submittingRef.current = true;
    setSubmitting(true);
    setPanelError(null);
    try {
      let tokenToUse = token;
      if (resolveToken) {
        try {
          const fresh = await resolveToken();
          if (fresh) {
            tokenToUse = fresh;
          }
        } catch {
          // Keep the held token when no fresh id token is available.
        }
      }
      const response = await loadOwnTraces(tokenToUse);
      setTraces(response.traces);
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : new ApiError(0);
      if (apiError.status === 401) {
        onError(apiError);
        return;
      }
      if (apiError.status === 403) {
        setPanelError("Apenas administradores");
        return;
      }
      if (apiError.status === 422) {
        const fields = apiError.fields ?? [];
        setPanelError(
          fields.length > 0
            ? `Dados inválidos: ${fields.join(", ")}.`
            : "Dados inválidos.",
        );
        return;
      }
      setPanelError(GENERIC_ERROR);
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  };

  useEffect(() => {
    void loadTraces();
    // Mount-only auto-load (Plan 69 §D-F); refresh is manual.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { submitting, traces, panelError, loadTraces };
}

type TracePanelState = ReturnType<typeof useTracesState>;

interface TracePanelProps {
  state: TracePanelState;
}

export default function TracePanel({ state }: TracePanelProps) {
  const { submitting, traces, panelError, loadTraces } = state;

  return (
    <div>
      <p>
        <button
          type="button"
          className="btn-primary"
          disabled={submitting}
          onClick={() => void loadTraces()}
        >
          Atualizar
        </button>
      </p>
      <div aria-live="polite">
        {panelError ? <p className="error-text">{panelError}</p> : null}
      </div>
      {traces !== null ? (
        traces.length === 0 ? (
          <p className="empty-text">Nenhum trace encontrado</p>
        ) : (
          <div className="trace-list">
            {traces.map((trace) => (
              <TraceRow key={trace.task_id} trace={trace} />
            ))}
          </div>
        )
      ) : null}
    </div>
  );
}
