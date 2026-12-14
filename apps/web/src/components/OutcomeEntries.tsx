// Shared verbatim rendering of order commits and blocked entries:
// one copy for the chat outcome view and the admin trace panel, so
// both surfaces render identical chips/rows (Plan 64 §D4). This view
// computes no price, shipping, discount, or spend value (ADR 0001).

import type { BlockedEntry, OrderCommitView } from "../types";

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

export function BlockedRow({ entry }: { entry: BlockedEntry }) {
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

export function CommitList({ commits }: { commits: OrderCommitView[] }) {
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

export function BlockedList({ entries }: { entries: BlockedEntry[] }) {
  if (entries.length === 0) {
    return null;
  }
  return (
    <ul className="blocked-list">
      {entries.map((entry, index) => (
        <BlockedRow key={index} entry={entry} />
      ))}
    </ul>
  );
}
