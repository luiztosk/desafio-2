import { defineConfig } from "vitest/config";

// Pure-function lib tests run in the node environment (slice B).
// Component tests opt into jsdom per file with a
// `// @vitest-environment jsdom` docblock (slice C).
export default defineConfig({
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
