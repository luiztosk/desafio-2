import { defineConfig } from "vitest/config";

// Slice B: pure-function unit tests only (component tests are slice C).
export default defineConfig({
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
