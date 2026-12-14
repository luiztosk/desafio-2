// shadcn bridge contract (Plan 72 P0+P1, node environment): the
// Tailwind token bridge in index.css is aliases-only (var() refs to
// tokens.css semantic names, zero raw hex/oklch), dependency pins are
// exact with shadcn pinned at 4.24.1, the Vite Tailwind plugin is
// wired, and vendored ui/** files carry provenance headers with no
// network/auth strings (auth choke-point law, Plan 72 §5.5).

import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

function read(relative: string): string {
  return readFileSync(fileURLToPath(new URL(relative, import.meta.url)), "utf8");
}

const indexCss = read("./index.css");
const packageJson = JSON.parse(read("../package.json")) as {
  dependencies: Record<string, string>;
  devDependencies: Record<string, string>;
};
const viteConfig = read("../vite.config.ts");
const componentsJson = JSON.parse(read("../components.json")) as {
  style: string;
  rsc: boolean;
  iconLibrary: string;
  tailwind: { cssVariables: boolean; css: string };
};

const RAW_HEX = /#[0-9a-fA-F]{3,8}\b/;
const UI_ITEMS = ["button", "sheet", "collapsible", "dropdown-menu"] as const;
const EXACT_PINNED = [
  "tailwindcss",
  "@tailwindcss/vite",
  "radix-ui",
  "lucide-react",
  "class-variance-authority",
  "clsx",
  "tailwind-merge",
] as const;

describe("index.css token bridge (Plan 72 §5.3)", () => {
  it("wires Tailwind v4 and maps @theme inline colors to bridge vars", () => {
    expect(indexCss).toContain('@import "tailwindcss";');
    expect(indexCss).toContain("@theme inline");
    expect(indexCss).toContain("--color-background: var(--background);");
    expect(indexCss).toContain("--color-ring: var(--ring);");
  });

  it("aliases bridge vars to tokens.css semantic names", () => {
    expect(indexCss).toContain("--background: var(--surface-ground);");
    expect(indexCss).toContain("--primary: var(--accent-brand);");
    expect(indexCss).toContain("--ring: var(--accent-text);");
    expect(indexCss).toContain("--radius: var(--radius-md);");
    expect(indexCss).toContain("--destructive: var(--danger);");
    expect(indexCss).toContain("--sidebar-ring: var(--accent-text);");
  });

  it("carries zero raw hex and zero oklch literals", () => {
    expect(indexCss).not.toMatch(RAW_HEX);
    expect(indexCss).not.toContain("oklch(");
  });

  it("does not import shadcn/tailwind.css (vendored files need none of it)", () => {
    expect(indexCss).not.toContain('@import "shadcn/tailwind.css"');
  });
});

describe("exact dependency pins (Plan 72 §5.2)", () => {
  it("pins every added dependency exactly (no ^ or ~ ranges)", () => {
    for (const name of EXACT_PINNED) {
      const version = packageJson.dependencies[name];
      expect(version, name).toMatch(/^\d+\.\d+\.\d+$/);
    }
  });

  it("pins the shadcn CLI devDependency at 4.24.1 exactly", () => {
    expect(packageJson.devDependencies["shadcn"]).toBe("4.24.1");
  });

  it("freezes components.json to the Radix new-york-v4 flavor", () => {
    expect(componentsJson.style).toBe("new-york-v4");
    expect(componentsJson.rsc).toBe(false);
    expect(componentsJson.iconLibrary).toBe("lucide");
    expect(componentsJson.tailwind.cssVariables).toBe(true);
    expect(componentsJson.tailwind.css).toBe("src/index.css");
  });
});

describe("Vite Tailwind wiring (Plan 72 §5.4)", () => {
  it("registers tailwindcss() between react() and productionCsp()", () => {
    expect(viteConfig).toContain(
      "plugins: [react(), tailwindcss(), productionCsp()]",
    );
    expect(viteConfig).toContain('"@"');
  });
});

describe("vendored ui primitives (Plan 72 §5.2 provenance)", () => {
  for (const item of UI_ITEMS) {
    it(`${item}.tsx exists with provenance header and no auth strings`, () => {
      const path = `./components/ui/${item}.tsx`;
      expect(
        existsSync(fileURLToPath(new URL(path, import.meta.url))),
      ).toBe(true);
      const source = read(path);
      expect(source).toContain(
        `https://ui.shadcn.com/r/styles/new-york-v4/${item}.json`,
      );
      expect(source).toContain("2026-12-14");
      expect(source).toContain("registryDependencies");
      expect(source).not.toContain("fetch(");
      expect(source).not.toContain("Authorization");
      expect(source).not.toMatch(RAW_HEX);
    });
  }
});
