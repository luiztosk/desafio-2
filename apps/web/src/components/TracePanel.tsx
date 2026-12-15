// Own-traces split pane (Plan 80 FE-2, ACC-118/119/120/121): App owns
// useTracesState in the authenticated shell and passes the resulting
// state here as a controlled presentational component. The hook no
// longer auto-loads on mount (App loads fresh on open, on terminal
// poll results while open, and via the circular refresh button);
// scope comes from the token sub server-side and there are no
// user/limit inputs. A fresh non-empty resolveToken() result wins
// (Plan 64 §D1 pattern); on rejection/empty the held token prop is
// used. The per-row user_id is deliberately not rendered. A
// tokenEpoch bump resets the slate so no rows leak across accounts.

import { useEffect, useRef, useState } from "react";
import { ApiError, loadOwnTraces } from "../apiClient";
import type { ToolCallView, TraceRecordView } from "../types";
import type { LocalTurn } from "./ChatPanel";
import { RefreshCwIcon } from "./AuthoredIcons";
import { BlockedList, CommitList } from "./OutcomeEntries";
import TurnOutcomeView from "./TurnOutcomeView";

interface UseTracesStateArgs {
  token: string;
  resolveToken?: () => Promise<string>;
  onError: (error: ApiError) => void;
  resetEpoch?: number;
  sessionId?: string | null;
}

const GENERIC_ERROR = "Algo deu errado. Tente novamente.";

// Per-turn spend (ACC-118 frozen): when tool_calls is present (even
// []), the sum in array order of done paid per-tool spends, plain JS
// accumulation with String(result) and no rounding. When tool_calls
// is ABSENT (undefined — pre-enrichment record, ACC-121 principal
// resolution), there is no tool data to sum, so the row falls back to
// String(trace.spend_total_usdc), the true per-turn spend shipped on
// the record. No cap line and no cross-turn total anywhere.
function turnSpendLabel(trace: TraceRecordView): string {
  if (trace.tool_calls === undefined) {
    return `Gasto do turno: ${String(trace.spend_total_usdc)} USDC`;
  }
  let total = 0;
  for (const call of trace.tool_calls) {
    if (call.kind === "paid" && call.outcome === "done") {
      total += call.spend_usdc;
    }
  }
  return `Gasto do turno: ${String(total)} USDC`;
}

function chipClassName(call: ToolCallView): string {
  if (call.outcome === "blocked") {
    return "tool-chip tool-chip--blocked";
  }
  if (call.kind === "free") {
    return "tool-chip tool-chip--free";
  }
  return "tool-chip tool-chip--paid";
}

function chipTextSuffix(call: ToolCallView): string {
  if (call.outcome === "blocked") {
    return "bloqueado";
  }
  if (call.kind === "free") {
    return "grátis";
  }
  return "pago";
}

function chipVisibleText(call: ToolCallView): string {
  if (call.kind === "paid") {
    return `${call.tool} ${String(call.spend_usdc)} USDC`;
  }
  return call.tool;
}

function ToolChips({ trace }: { trace: TraceRecordView }) {
  if (trace.tool_calls === undefined || trace.tool_calls.length === 0) {
    return null;
  }
  return (
    <ul className="tool-chip-list">
      {trace.tool_calls.map((call, index) => (
        <li
          key={index}
          className={chipClassName(call)}
          aria-label={`${call.tool} — ${chipTextSuffix(call)}`}
        >
          {chipVisibleText(call)}
        </li>
      ))}
    </ul>
  );
}

// Bounded per-call detail inside the expansion (Plan 80 §B.3): params
// scalars verbatim as "key: value" entries and the result string
// as-is (mono). Absent fields render nothing.
function ToolCallDetails({ trace }: { trace: TraceRecordView }) {
  if (trace.tool_calls === undefined) {
    return null;
  }
  return (
    <>
      {trace.tool_calls.map((call, index) => {
        const params = call.params ?? {};
        const result =
          typeof call.result === "string" && call.result !== ""
            ? call.result
            : null;
        if (Object.keys(params).length === 0 && result === null) {
          return null;
        }
        return (
          <div key={index} className="tool-call-detail">
            <span className="mono">{call.tool}</span>
            {Object.entries(params).map(([key, value]) => (
              <span key={key} className="mono">
                {key}: {String(value)}
              </span>
            ))}
            {result !== null ? <p className="mono">{result}</p> : null}
          </div>
        );
      })}
    </>
  );
}

function matchedTurnOf(
  trace: TraceRecordView,
  turns: readonly LocalTurn[],
): LocalTurn | null {
  if (trace.task_id === "") {
    return null;
  }
  return (
    turns.find(
      (turn) => (turn.taskId ?? turn.response?.task_id) === trace.task_id,
    ) ?? null
  );
}

// Expansion body (ACC-119): the matched turn's user message as plain
// text authored "Você" (never markdown-parsed) and, when a response
// exists, the assistant reply through the existing TurnOutcomeView
// path — which already renders that response's commits/blocked, so
// the trace lists are not re-rendered in that path (no duplicates).
// Without a matched response (unmatched, pending, or failed), the
// trace's own commits/blocked render instead; no messages invented.
function TraceExpansion({
  trace,
  turn,
}: {
  trace: TraceRecordView;
  turn: LocalTurn | null;
}) {
  const response = turn?.response ?? null;
  return (
    <div className="trace-expansion">
      {/* Independent horizontal scroll (ACC-119): wide content scrolls
          inside the expansion, never widening pane/grid/page. */}
      <div className="trace-expansion-scroll">
        {turn === null ? (
          <p>Mensagem não carregada nesta conversa.</p>
        ) : (
          <>
            <p className="trace-user-label">
              <span className="bubble-author">Você</span>{" "}
              <span>{turn.userMessage}</span>
            </p>
            {response !== null ? (
              <TurnOutcomeView response={response} />
            ) : null}
          </>
        )}
        {response !== null ? null : (
          <>
            <CommitList commits={trace.commits} />
            <BlockedList entries={trace.blocked} />
          </>
        )}
        <ToolCallDetails trace={trace} />
      </div>
    </div>
  );
}

function TraceRow({
  trace,
  turns,
}: {
  trace: TraceRecordView;
  turns: readonly LocalTurn[];
}) {
  const [expanded, setExpanded] = useState(false);
  const turn = matchedTurnOf(trace, turns);
  return (
    <div className="trace-row">
      <button
        type="button"
        className="trace-row-toggle"
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        <span className="trace-row-head">
          <span className="trace-created mono">{trace.created_at}</span>
          <span className="status-badge">{trace.status}</span>
          <span className="task-id mono">{trace.task_id}</span>
          <span className="trace-spend mono">{turnSpendLabel(trace)}</span>
        </span>
      </button>
      <ToolChips trace={trace} />
      {expanded ? <TraceExpansion trace={trace} turn={turn} /> : null}
    </div>
  );
}

export function useTracesState({
  token,
  resolveToken,
  onError,
  resetEpoch,
  sessionId,
}: UseTracesStateArgs) {
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const [traces, setTraces] = useState<TraceRecordView[] | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);
  const sessionIdRef = useRef(sessionId);
  sessionIdRef.current = sessionId;

  // Account switch slate reset (tokenEpoch semantics unchanged): a
  // bumped epoch clears rows/errors so nothing leaks across accounts.
  // The initial mount runs this with already-empty state (no-op), and
  // there is deliberately no mount auto-load anymore — App calls
  // loadTraces on open, on terminal poll results while open, and via
  // the manual refresh button (ACC-120: closed split = no fetch).
  useEffect(() => {
    setTraces(null);
    setPanelError(null);
  }, [resetEpoch]);

  // Session switch slate clear: stale rows of the previous conversation
  // are never shown; the App conversation effect (or a manual refresh)
  // loads the new session's traces next.
  useEffect(() => {
    setTraces(null);
    setPanelError(null);
  }, [sessionId]);

  const loadTraces = async () => {
    if (submittingRef.current) {
      return;
    }
    const requestedSession = sessionIdRef.current;
    if (
      requestedSession === null ||
      (typeof requestedSession === "string" && requestedSession.trim() === "")
    ) {
      setTraces([]);
      setPanelError(null);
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
      const response = await loadOwnTraces(tokenToUse, requestedSession);
      if (sessionIdRef.current === requestedSession) {
        setTraces(response.traces);
      }
    } catch (caught) {
      const apiError = caught instanceof ApiError ? caught : new ApiError(0);
      if (apiError.status === 401) {
        onError(apiError);
        return;
      }
      if (sessionIdRef.current !== requestedSession) {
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
      if (sessionIdRef.current !== requestedSession) {
        void loadTraces();
      }
    }
  };

  return { submitting, traces, panelError, loadTraces };
}

type TracePanelState = ReturnType<typeof useTracesState>;

interface TracePanelProps {
  state: TracePanelState;
  turns?: readonly LocalTurn[];
}

export default function TracePanel({ state, turns = [] }: TracePanelProps) {
  const { submitting, traces, panelError, loadTraces } = state;

  return (
    <section aria-label="Traces" className="traces-pane">
      <div className="traces-pane-header">
        <h2 className="traces-pane-title">Traces</h2>
        <button
          type="button"
          className="traces-refresh-button"
          aria-label="Atualizar traces"
          title="Atualizar traces"
          disabled={submitting}
          onClick={() => void loadTraces()}
        >
          <RefreshCwIcon />
          <span className="sr-only">Atualizar traces</span>
        </button>
      </div>
      <div aria-live="polite">
        {panelError ? <p className="error-text">{panelError}</p> : null}
      </div>
      {traces !== null ? (
        traces.length === 0 ? (
          <p className="empty-text">Nenhum trace nesta conversa ainda</p>
        ) : (
          <div className="trace-list">
            {traces.map((trace) => (
              <TraceRow key={trace.task_id} trace={trace} turns={turns} />
            ))}
          </div>
        )
      ) : null}
    </section>
  );
}
