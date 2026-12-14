import { defineConfig } from "vitest/config";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Pure-function lib tests run in the node environment (slice B).
// Component tests opt into jsdom per file with a
// `// @vitest-environment jsdom` docblock (slice C).
// The `@` alias mirrors vite.config.ts so vendored ui/** `@/lib/utils`
// imports resolve under vitest exactly as under Vite (Plan 72 P1).
export default defineConfig({
  resolve: {
    alias: {
      "@": path.resolve(fileURLToPath(new URL(".", import.meta.url)), "src"),
    },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
