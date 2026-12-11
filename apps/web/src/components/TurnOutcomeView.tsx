// Per-turn outcome rendering (Plan 30 §2.2): read-only. Commits and blocked
// entries render verbatim; this view computes no price, shipping, discount,
// or spend value anywhere (ADR 0001).

import type { BlockedEntry, ChatResponse, OrderCommitView } from "../types";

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
      <li>
        <span>blocked: {blocked}</span>{" "}
        <span>tool: {tool}</span>{" "}
        <span>required: {String(required)}</span>{" "}
        <span>remaining: {String(remaining)}</span>
      </li>
    );
  }
  // Unknown shape: render every key/value verbatim, never hide an entry.
  return (
    <li>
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
    <ul>
      {commits.map((commit, index) => (
        <li
          key={`${commit.store}-${commit.product_id}-${index}`}
          style={{ border: "1px solid #ccc", padding: 8, marginTop: 6 }}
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

  return (
    <div>
      {response.status === "clarification" ? (
        clarification !== null ? (
          <p>
            <strong>Esclarecimento:</strong> {clarification}
          </p>
        ) : text !== null ? (
          <p>{text}</p>
        ) : null
      ) : text !== null ? (
        <p>{text}</p>
      ) : null}
      {response.status === "cancelled" ? (
        <p>
          <span>Cancelada</span>
        </p>
      ) : null}
      <CommitList commits={commits} />
      {blocked.length > 0 ? (
        <ul>
          {blocked.map((entry, index) => (
            <BlockedRow key={index} entry={entry} />
          ))}
        </ul>
      ) : null}
      <small style={{ fontFamily: "monospace" }}>{response.task_id}</small>
    </div>
  );
}
