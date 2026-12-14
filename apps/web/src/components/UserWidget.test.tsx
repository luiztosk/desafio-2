// @vitest-environment jsdom
// UserWidget contract (Plan 70 §D1/§D6): email or active-session
// fallback, initials avatar, Administrador badge iff admin, and the
// aria-expanded / aria-controls toggle wiring to the side panel.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import UserWidget, { initialsFromEmail } from "./UserWidget";

afterEach(() => {
  cleanup();
});

describe("UserWidget", () => {
  it("renders the email when provided", () => {
    render(
      <UserWidget
        email="user@example.com"
        isAdmin={false}
        open={false}
        onToggle={vi.fn()}
      />,
    );
    expect(screen.getByText("user@example.com")).toBeTruthy();
    expect(screen.queryByText("Sessão ativa")).toBeNull();
  });

  it("renders the active-session fallback and ? avatar when email is null", () => {
    const { container } = render(
      <UserWidget email={null} isAdmin={false} open={false} onToggle={vi.fn()} />,
    );
    expect(screen.getByText("Sessão ativa")).toBeTruthy();
    expect(container.querySelector(".user-widget-avatar")?.textContent).toBe(
      "?",
    );
  });

  it("shows the Administrador badge iff isAdmin", () => {
    const { rerender } = render(
      <UserWidget
        email="user@example.com"
        isAdmin={false}
        open={false}
        onToggle={vi.fn()}
      />,
    );
    expect(screen.queryByText("Administrador")).toBeNull();
    rerender(
      <UserWidget email="user@example.com" isAdmin open={false} onToggle={vi.fn()} />,
    );
    expect(screen.getByText("Administrador")).toBeTruthy();
  });

  it("mirrors open in aria-expanded and controls the side panel", () => {
    const { rerender } = render(
      <UserWidget email={null} isAdmin={false} open={false} onToggle={vi.fn()} />,
    );
    const toggleClosed = document.getElementById("user-widget-toggle");
    expect(toggleClosed).not.toBeNull();
    expect(toggleClosed?.getAttribute("aria-expanded")).toBe("false");
    expect(toggleClosed?.getAttribute("aria-controls")).toBe("side-panel");
    expect(toggleClosed?.className).toContain("user-widget");

    rerender(
      <UserWidget email={null} isAdmin={false} open onToggle={vi.fn()} />,
    );
    const toggleOpen = document.getElementById("user-widget-toggle");
    expect(toggleOpen?.getAttribute("aria-expanded")).toBe("true");
    expect(toggleOpen?.getAttribute("aria-controls")).toBe("side-panel");
  });

  it("calls onToggle exactly once when clicked", () => {
    const onToggle = vi.fn();
    render(
      <UserWidget
        email="user@example.com"
        isAdmin={false}
        open={false}
        onToggle={onToggle}
      />,
    );
    fireEvent.click(document.getElementById("user-widget-toggle") as HTMLElement);
    expect(onToggle).toHaveBeenCalledTimes(1);
  });
});

describe("initialsFromEmail", () => {
  it("returns the uppercased first letter of the local part", () => {
    expect(initialsFromEmail("user@example.com")).toBe("U");
    expect(initialsFromEmail("alice-fiction@example.com")).toBe("A");
  });

  it("returns ? for null and blank emails", () => {
    expect(initialsFromEmail(null)).toBe("?");
    expect(initialsFromEmail("")).toBe("?");
    expect(initialsFromEmail("   ")).toBe("?");
  });
});
