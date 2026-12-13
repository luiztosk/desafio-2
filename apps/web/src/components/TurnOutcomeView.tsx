// Per-turn outcome rendering (Plan 30 §2.2, Plan 54 P1-1 slice C):
// read-only. Assistant text and clarification go through the safe
// markdown renderer; commits and blocked entries render verbatim as
// chips/rows. This view computes no price, shipping, discount, or
// spend value anywhere (ADR 0001).

import type { BlockedEntry, ChatResponse, OrderCommitView } from "../types";
import AgentMarkdown from "./AgentMarkdown";

function stringifyValue(value: unknown): string {
  if (typeof value === "string") {
    return value;
  }
  if (value === undefined) {
    return "undefined";
  }
  const json = JSON.stringify(value);
  return json ?? String(value);
}

function BlockedRow({ entry }: { entry: BlockedEntry }) {
  const { blocked, tool, required, remaining } = entry;
  const canonical =
    typeof blocked === "string" &&
    typeof tool === "string" &&
    typeof required === "number" &&
    typeof remaining === "number";
  if (canonical) {
    return (
      <li className="blocked-row">
        <span>blocked: {blocked}</span>{" "}
        <span>tool: {tool}</span>{" "}
        <span>required: {String(required)}</span>{" "}
        <span>remaining: {String(remaining)}</span>
      </li>
    );
  }
  // Unknown shape: render every key/value verbatim, never hide an entry.
  return (
    <li className="blocked-row">
      {Object.entries(entry).map(([key, value]) => (
        <div key={key}>
          {key}: {stringifyValue(value)}
        </div>
      ))}
    </li>
  );
}

function CommitList({ commits }: { commits: OrderCommitView[] }) {
  if (commits.length === 0) {
    return null;
  }
  return (
    <ul className="commit-list">
      {commits.map((commit, index) => (
        <li
          key={`${commit.store}-${commit.product_id}-${index}`}
          className="commit-chip"
        >
          <div>Loja: {commit.store}</div>
          <div>Produto: {commit.product_id}</div>
          <div>Cupom: {commit.coupon_code ?? "sem cupom"}</div>
        </li>
      ))}
    </ul>
  );
}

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
      {blocked.length > 0 ? (
        <ul className="blocked-list">
          {blocked.map((entry, index) => (
            <BlockedRow key={index} entry={entry} />
          ))}
        </ul>
      ) : null}
      <small className="task-id">{response.task_id}</small>
    </div>
  );
}
