// Anti-drift contract (Plan 70, node environment): canonical tokens
// live only in design/identity/tokens.css; web and deck consumers
// import it exactly once and carry no raw hex / oklch( literals.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const tokens = readFileSync(
  fileURLToPath(new URL("../../../design/identity/tokens.css", import.meta.url)),
  "utf8",
);

const styles = readFileSync(
  fileURLToPath(new URL("./styles.css", import.meta.url)),
  "utf8",
);

const deck = readFileSync(
  fileURLToPath(
    new URL("../../../presentation/slides/assets/deck.css", import.meta.url),
  ),
  "utf8",
);

const IMPORT = '@import "../../../design/identity/tokens.css";';
const RAW_HEX = /#[0-9a-fA-F]{3,8}\b/;

function countOccurrences(haystack: string, needle: string): number {
  return haystack.split(needle).length - 1;
}

describe("design/identity/tokens.css (canonical source)", () => {
  it("exists and defines the semantic tokens in use", () => {
    expect(tokens).toContain("--surface-ground:");
    expect(tokens).toContain("--proof:");
    expect(tokens).toContain("--state-verified:");
  });
});

describe("apps/web/src/styles.css (anti-drift)", () => {
  it("imports tokens.css exactly once", () => {
    expect(countOccurrences(styles, IMPORT)).toBe(1);
    expect(countOccurrences(styles, "@import")).toBe(1);
  });

  it("has zero raw hex and zero oklch literals", () => {
    expect(styles).not.toMatch(RAW_HEX);
    expect(styles).not.toContain("oklch(");
  });
});

describe("presentation/slides/assets/deck.css (anti-drift)", () => {
  it("imports tokens.css exactly once", () => {
    expect(countOccurrences(deck, IMPORT)).toBe(1);
    expect(countOccurrences(deck, "@import")).toBe(1);
  });

  it("has zero raw hex and zero oklch literals", () => {
    expect(deck).not.toMatch(RAW_HEX);
    expect(deck).not.toContain("oklch(");
  });
});
