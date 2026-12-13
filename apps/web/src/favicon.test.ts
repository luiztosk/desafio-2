// Favicon contract (Plan 58 §D5, node environment): index.html carries
// exactly the inline SVG data-URI icon (dark tile), never an http icon.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const html = readFileSync(
  fileURLToPath(new URL("../index.html", import.meta.url)),
  "utf8",
);

describe("index.html favicon (Plan 58 §D5)", () => {
  it("declares the inline SVG data-URI icon on the dark ground", () => {
    expect(html).toContain('rel="icon"');
    expect(html).toContain("data:image/svg+xml");
    expect(html).toContain("%2307090d");
  });

  it("has no external http icon href", () => {
    expect(html).not.toMatch(/<link[^>]*rel="icon"[^>]*href="http/);
  });
});
