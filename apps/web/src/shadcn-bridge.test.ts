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
const UI_ITEMS = [
  "button",
  "sheet",
  "collapsible",
  "dropdown-menu",
  "bubble",
  "message",
  "message-scroller",
  "input-group",
  "input",
  "textarea",
] as const;
const EXACT_PINNED = [
  "tailwindcss",
  "@tailwindcss/vite",
  "radix-ui",
  "lucide-react",
  "class-variance-authority",
  "clsx",
  "tailwind-merge",
  "@shadcn/react",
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

  it("replicates only scroll-fade-b from shadcn tailwind.css (Plan 78 S2.2)", () => {
    expect(indexCss).toContain("@property --scroll-fade-b");
    expect(indexCss).toContain("@property --scroll-fade-mask");
    expect(indexCss).toContain("@keyframes scroll-fade-reveal-b");
    expect(indexCss).toContain("@utility scroll-fade-b");
    expect(indexCss).toContain("black calc(100% - var(--scroll-fade-b, 0px))");
    // The declarations that make the utility actually paint the fade:
    // a dropped mask/composite/animation line leaves a dead utility.
    expect(indexCss).toContain("initial-value: 0px;");
    expect(indexCss).toContain("--scroll-fade-b: 0px;");
    expect(indexCss).toContain("transparent 100%");
    expect(indexCss).toContain("-webkit-mask-image: var(--scroll-fade-mask);");
    expect(indexCss).toContain("mask-image: var(--scroll-fade-mask);");
    expect(indexCss).toContain("mask-composite: intersect;");
    expect(indexCss).toContain("mask-repeat: no-repeat;");
    expect(indexCss).toContain("animation-timeline: scroll(self y);");
    // ONLY the bottom utility is replicated, never its siblings.
    expect(indexCss).not.toContain("@utility scroll-fade-t");
    expect(indexCss).not.toContain("@utility scroll-fade-l");
    expect(indexCss).not.toContain("@utility scroll-fade-r");
  });
});

// ChatPanel scroller Provider props have no DOM footprint once settled
// in jsdom (no data-pending-scroll/autoscrolling attributes survive
// act; verified by probe), so — like the vite/index.css pins above —
// they are pinned at source-contract level. Geometry/live-edge follow
// behavior stays browser-probe territory (ACC-113), never faked here.
describe("ChatPanel scroller provider contract (Plan 78, ACC-113)", () => {
  const chatPanelSource = read("./components/ChatPanel.tsx");

  it("remounts the scroller per conversation (Provider key)", () => {
    expect(chatPanelSource).toContain("key={activeConversation.id}");
  });

  it("autoscrolls from the last anchor by default", () => {
    expect(chatPanelSource).toMatch(
      /<MessageScrollerProvider[\s\S]{0,200}autoScroll/,
    );
    expect(chatPanelSource).toContain(
      'defaultScrollPosition="last-anchor"',
    );
    expect(chatPanelSource).not.toContain('defaultScrollPosition="end"');
    expect(chatPanelSource).not.toContain('defaultScrollPosition="start"');
  });
});

// Composer autosize has no jsdom footprint: scrollHeight is 0 and
// no layout runs, so the 160px cap arithmetic is pinned at
// source-contract level — the same mechanism as the ACC-113 scroller
// pins above. This does NOT claim rendered geometry; the CSS-side
// max-height pin (below) and the browser screenshots carry that.
describe("ChatPanel composer autosize contract (Plan 78, ACC-116)", () => {
  const chatPanelSource = read("./components/ChatPanel.tsx");
  const stylesCss = read("./styles.css");

  it("caps imperative autosize at the same 160px as the CSS hook", () => {
    expect(chatPanelSource).toContain("const COMPOSER_MAX_HEIGHT_PX = 160;");
    expect(chatPanelSource).toMatch(
      /Math\.min\(element\.scrollHeight, COMPOSER_MAX_HEIGHT_PX\)/,
    );
  });

  it("gives the InputGroup the growing flex slot in the composer row", () => {
    expect(stylesCss).toContain(
      ".composer-group {\n  flex: 1;\n  min-width: 0;\n}",
    );
  });

  // Composer focus chrome (slice composer-focus-send-side): the
  // scoped rules below have no jsdom footprint (vitest never loads
  // the styles.css cascade; import.meta.url is http-scheme there),
  // so they are pinned at file level like the autosize contract
  // above. A deleted rule leaves every DOM test in
  // ChatPanel.test.tsx green while the square textarea outline
  // (M4) or the group focus shadow (M5) returns in a browser.
  it("suppresses the global textarea outline on the composer field", () => {
    expect(stylesCss).toMatch(
      /\.composer-input:focus\s*\{[^}]*outline:\s*none/,
    );
  });

  it("recolors the group border and suppresses its shadow on focus-within", () => {
    expect(stylesCss).toMatch(
      /\.composer-group:focus-within\s*\{[^}]*border-color:\s*var\(--ring\)/,
    );
    expect(stylesCss).toMatch(
      /\.composer-group:focus-within\s*\{[^}]*box-shadow:\s*none/,
    );
  });
});

describe("styles.css scroller retirements (Plan 78)", () => {
  const stylesCss = read("./styles.css");

  it("keeps the transcript a fixed-height scroller host, not a scroll container", () => {
    expect(stylesCss).toContain("\n  height: min(72vh, 720px);");
    expect(stylesCss).not.toContain("max-height: min(72vh, 720px)");
    expect(stylesCss).toContain(
      '.transcript [data-slot="message-scroller"]',
    );
  });

  it("leaves the retired bubble/chrome selectors retired", () => {
    for (const retired of [
      ".bubble-row",
      ".bubble-list",
      ".bubble-user",
      ".bubble-assistant",
      ".bubble-error",
      ".bubble-thinking",
      ".bubble-markdown {",
      ".retry-button",
      ".send-button",
    ]) {
      expect(stylesCss, retired).not.toContain(retired);
    }
    expect(stylesCss).toContain(".thinking-status {");
    // Composer cap pin (Plan 78 §3.6, ACC-116): the imperative
    // 160px autosize in ChatPanel keeps its CSS-side behavior hook.
    expect(stylesCss).toContain("max-height: 160px;");
  });
});

// Dark scrollbars + independent horizontal scroll frames (ACC-119
// polish): `color-scheme: dark` is pinned per shipped scrollable
// selector (never a :root/global rule), and the markdown table frame
// carries its own overflow/min-width contract. File-level pins: jsdom
// never loads the cascade, so a dropped declaration would otherwise
// pass every DOM test while the browser scrollbar/frame regresses.
describe("styles.css dark scrollbars and table scroll frame (ACC-119)", () => {
  const stylesCss = read("./styles.css");

  it("pins color-scheme: dark on every shipped scrollable region", () => {
    expect(stylesCss).toMatch(
      /\.account-sheet-content\s*\{[^}]*color-scheme:\s*dark/,
    );
    expect(stylesCss).toMatch(/\.transcript\s*\{[^}]*color-scheme:\s*dark/);
    expect(stylesCss).toMatch(
      /\.transcript \[data-slot="message-scroller-viewport"\]\s*\{[^}]*color-scheme:\s*dark/,
    );
    expect(stylesCss).toMatch(
      /\.composer-input\s*\{[^}]*color-scheme:\s*dark/,
    );
    // First `.traces-pane {` occurrence is the desktop rule.
    expect(stylesCss).toMatch(/\.traces-pane\s*\{[^}]*color-scheme:\s*dark/);
    expect(stylesCss).toMatch(
      /\.trace-expansion-scroll\s*\{[^}]*color-scheme:\s*dark/,
    );
    expect(stylesCss).toMatch(
      /\.markdown-table-wrap\s*\{[^}]*color-scheme:\s*dark/,
    );
  });

  it("keeps dark scrollbars off :root (per-region only)", () => {
    expect(stylesCss).not.toMatch(/:root\s*\{[^}]*color-scheme/);
  });

  it("pins always-visible vertical scrollbars on the transcript viewport and traces pane", () => {
    expect(stylesCss).toMatch(
      /\.transcript \[data-slot="message-scroller-viewport"\]\s*\{[^}]*overflow-y:\s*scroll/,
    );
    // First `.traces-pane {` occurrence is the desktop rule.
    expect(stylesCss).toMatch(
      /\.traces-pane\s*\{[^}]*overflow-y:\s*scroll/,
    );
  });

  it("pins the markdown table wrap scroll contract", () => {
    expect(stylesCss).toMatch(
      /\.markdown-table-wrap\s*\{[^}]*overflow-x:\s*auto/,
    );
    expect(stylesCss).toMatch(
      /\.markdown-table-wrap\s*\{[^}]*min-width:\s*0/,
    );
    expect(stylesCss).toMatch(
      /\.markdown-table-wrap\s*\{[^}]*max-width:\s*100%/,
    );
  });

  it("pins the traces toggle as a compact stacked caption button", () => {
    expect(stylesCss).toMatch(
      /\.traces-toggle\s*\{[^}]*flex-direction:\s*column/,
    );
    expect(stylesCss).toMatch(/\.traces-toggle-label\s*\{[^}]*font-size:/);
  });
});

describe("exact dependency pins (Plan 72 §5.2)", () => {
  it("pins every added dependency exactly (no ^ or ~ ranges)", () => {
    for (const name of EXACT_PINNED) {
      const version = packageJson.dependencies[name];
      expect(version, name).toMatch(/^\d+\.\d+\.\d+$/);
    }
  });

  it("pins @shadcn/react at 0.3.1 exactly as the sole new dependency", () => {
    expect(packageJson.dependencies["@shadcn/react"]).toBe("0.3.1");
    expect(packageJson.dependencies["cn"]).toBeUndefined();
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
