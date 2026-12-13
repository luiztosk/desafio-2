// @vitest-environment jsdom
// CollapsiblePanel contract (Plan 58 §D2): collapsed by default,
// children stay mounted while collapsed (hidden body), toggle mirrors
// state into aria-expanded, and accessible name is the title.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import CollapsiblePanel from "./CollapsiblePanel";

afterEach(() => {
  cleanup();
});

function StatefulProbe() {
  const [value, setValue] = useState("");
  return (
    <input
      aria-label="Probe input"
      value={value}
      onChange={(event) => setValue(event.target.value)}
    />
  );
}

function renderPanel() {
  const utils = render(
    <CollapsiblePanel panelId="panel-settings" title="Configurações">
      <StatefulProbe />
    </CollapsiblePanel>,
  );
  const toggle = screen.getByRole("button", { name: "Configurações" });
  const body = utils.container.querySelector("#panel-settings-body");
  return { ...utils, toggle, body };
}

describe("CollapsiblePanel", () => {
  it("renders collapsed by default with the title as accessible name", () => {
    const { toggle, body } = renderPanel();
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(toggle.getAttribute("aria-controls")).toBe("panel-settings-body");
    expect(body).not.toBeNull();
    expect(body?.hasAttribute("hidden")).toBe(true);
  });

  it("expands on first click and collapses on second click", () => {
    const { toggle, body } = renderPanel();
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(body?.hasAttribute("hidden")).toBe(false);
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(body?.hasAttribute("hidden")).toBe(true);
  });

  it("keeps child state mounted across collapse and expand", () => {
    const { toggle } = renderPanel();
    const input = screen.getByLabelText("Probe input");
    fireEvent.change(input, { target: { value: "typed-value" } });
    fireEvent.click(toggle);
    fireEvent.click(toggle);
    expect(screen.getByLabelText("Probe input")).toHaveProperty(
      "value",
      "typed-value",
    );
  });

  it("starts expanded when defaultOpen is true", () => {
    const utils = render(
      <CollapsiblePanel panelId="panel-probe" title="Conta" defaultOpen>
        <p>probe body</p>
      </CollapsiblePanel>,
    );
    const toggle = screen.getByRole("button", { name: "Conta" });
    expect(toggle.id).toBe("panel-probe-toggle");
    expect(toggle.getAttribute("type")).toBe("button");
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    expect(toggle.getAttribute("aria-controls")).toBe("panel-probe-body");
    expect(
      utils.container.querySelector("section")?.getAttribute("aria-label"),
    ).toBe("Conta");
    const body = utils.container.querySelector("#panel-probe-body");
    expect(body?.hasAttribute("hidden")).toBe(false);
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(body?.hasAttribute("hidden")).toBe(true);
  });

  it("starts collapsed when defaultOpen is explicitly false", () => {
    render(
      <CollapsiblePanel panelId="panel-probe-2" title="Conta" defaultOpen={false}>
        <p>probe body</p>
      </CollapsiblePanel>,
    );
    const toggle = screen.getByRole("button", { name: "Conta" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
  });
});
