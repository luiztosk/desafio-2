// @vitest-environment jsdom
// Hardender mutation tests for authored cn (lib/utils, Plan 72):
// twMerge conflict resolution and clsx conditional composition are
// both load-bearing for the vendored Button variant+className merge
// (ui/button calls cn(buttonVariants({ variant, size, className }))).
// No pre-existing suite asserted either behavior, so dropping
// twMerge or clsx from cn survived every consumer test.

import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { cn } from "../lib/utils";
import { Button } from "./ui/button";

afterEach(() => {
  cleanup();
});

describe("cn (authored lib/utils)", () => {
  it("resolves conflicting tailwind classes last-wins via twMerge", () => {
    const merged = cn("px-4 py-2", "px-2");
    expect(merged).toContain("px-2");
    expect(merged).toContain("py-2");
    expect(merged).not.toContain("px-4");
  });

  it("composes conditional clsx inputs (false/null/undefined/nested/object)", () => {
    expect(
      cn("a", false, null, undefined, ["b", ["c"]], { d: true, e: false }, ""),
    ).toBe("a b c d");
  });

  it("keeps non-conflicting classes from every input", () => {
    expect(cn("alpha", ["beta"], { gamma: true })).toBe("alpha beta gamma");
  });
});

describe("Button variant+className merge (cn consumer)", () => {
  it("lets className override default-variant padding via conflict resolution", () => {
    render(<Button className="px-2">probe</Button>);
    const button = screen.getByRole("button", { name: "probe" });
    expect(button.className).toContain("px-2");
    expect(button.className).not.toContain("px-4");
    expect(button.className).toContain("py-2");
  });

  it("keeps variant classes alongside a non-conflicting className", () => {
    render(
      <Button variant="secondary" className="btn-secondary">
        probe-secondary
      </Button>,
    );
    const button = screen.getByRole("button", { name: "probe-secondary" });
    expect(button.className).toContain("bg-secondary");
    expect(button.className).toContain("btn-secondary");
    expect(button.getAttribute("data-variant")).toBe("secondary");
  });
});
