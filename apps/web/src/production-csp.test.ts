// Production CSP contract (Plan 66, node environment): the exact CSP
// literal lives exactly once in vite.config.ts behind a build-only
// plugin, and the source index.html carries no CSP of its own.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const viteConfig = readFileSync(
  fileURLToPath(new URL("../vite.config.ts", import.meta.url)),
  "utf8",
);

const html = readFileSync(
  fileURLToPath(new URL("../index.html", import.meta.url)),
  "utf8",
);

const EXPECTED_CSP =
  "default-src 'self'; script-src 'self'; object-src 'none'; base-uri 'self'; connect-src 'self' https://cognito-idp.us-east-1.amazonaws.com https://*.execute-api.us-east-1.amazonaws.com wss://*.execute-api.us-east-1.amazonaws.com; img-src 'self' data:; style-src 'self' 'unsafe-inline'";

describe("production CSP (Plan 66)", () => {
  it("pins the exact CSP literal exactly once in vite.config.ts", () => {
    expect(viteConfig.split(EXPECTED_CSP).length - 1).toBe(1);
  });

  it("is build-only so dev/HMR is unaffected", () => {
    expect(viteConfig).toContain("apply: \"build\"");
  });

  it("uses no directive a meta element cannot carry", () => {
    expect(EXPECTED_CSP).not.toContain("frame-ancestors");
    expect(EXPECTED_CSP).not.toContain("report-to");
    expect(EXPECTED_CSP).not.toContain("report-uri");
    expect(EXPECTED_CSP).not.toContain("Strict-Transport-Security");
  });

  it("keeps the source index.html free of any CSP", () => {
    expect(html).not.toContain("Content-Security-Policy");
  });

  it("wires productionCsp() into the plugin list", () => {
    expect(viteConfig).toContain(
      "plugins: [react(), tailwindcss(), productionCsp()]",
    );
  });

  it("inserts the meta before </head> via transformIndexHtml", () => {
    expect(viteConfig).toContain("transformIndexHtml");
    expect(viteConfig).toContain('html.replace("</head>",');
    expect(viteConfig).toContain("${meta}</head>");
  });
});
