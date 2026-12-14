// Favicon contract (Plan 70 landing, node environment): index.html
// references the vendored mark copy at /favicon.svg (master colors,
// 512 viewBox), never a data URI or an A-tile fill.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const html = readFileSync(
  fileURLToPath(new URL("../index.html", import.meta.url)),
  "utf8",
);

const favicon = readFileSync(
  fileURLToPath(new URL("../public/favicon.svg", import.meta.url)),
  "utf8",
);

describe("index.html favicon (Plan 70)", () => {
  it("links the vendored /favicon.svg icon", () => {
    expect(html).toContain('rel="icon"');
    expect(html).toContain('href="/favicon.svg"');
  });

  it("has no data URI and no A-tile percent-encoded fills", () => {
    expect(html).not.toContain("data:");
    expect(html).not.toContain("%23");
  });

  it("public/favicon.svg exists with master colors and 512 viewBox", () => {
    expect(favicon).toContain("#2EA043");
    expect(favicon).toContain("#D29922");
    expect(favicon).toContain('viewBox="0 0 512 512"');
  });
});
