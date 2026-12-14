// Per-turn outcome rendering (Plan 30 §2.2, Plan 54 P1-1 slice C):
// read-only. Assistant text and clarification go through the safe
// markdown renderer; commits and blocked entries render verbatim as
// chips/rows. This view computes no price, shipping, discount, or
// spend value anywhere (ADR 0001).

import type { ChatResponse } from "../types";
import AgentMarkdown from "./AgentMarkdown";
import { BlockedList, CommitList } from "./OutcomeEntries";

export default function TurnOutcomeView({ response }: { response: ChatResponse }) {
  const outcome = response.outcome ?? {
    text: null,
    clarification: null,
    commits: [],
    blocked: [],
  };
  const commits = outcome.commits ?? [];
  const blocked = outcome.blocked ?? [];
  const text =
    typeof outcome.text === "string" && outcome.text.trim() !== ""
      ? outcome.text
      : null;
  const clarification =
    typeof outcome.clarification === "string" &&
    outcome.clarification.trim() !== ""
      ? outcome.clarification
      : null;

  const showClarification =
    response.status === "clarification" && clarification !== null;
  const mainText = showClarification ? null : text;

  return (
    <div>
      {showClarification ? (
        <div className="clarification-callout">
          <strong>Esclarecimento:</strong>{" "}
          <AgentMarkdown content={clarification} />
        </div>
      ) : mainText !== null ? (
        <AgentMarkdown content={mainText} />
      ) : null}
      {response.status === "cancelled" ? (
        <p>
          <span className="status-badge">Cancelada</span>
        </p>
      ) : null}
      <CommitList commits={commits} />
      <BlockedList entries={blocked} />
      <small className="task-id">{response.task_id}</small>
    </div>
  );
}
