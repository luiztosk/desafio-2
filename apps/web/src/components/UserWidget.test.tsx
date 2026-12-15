// @vitest-environment jsdom
// UserWidget contract (Plan 71 §D1, Plan 78 P2-3): email or
// active-session fallback, initials avatar, Administrador badge iff
// admin. The widget is now the avatar-menu trigger: it forwards props
// and ref to its <button> for Radix Slot (asChild), and carries no
// toggle state of its own — the retired aria-expanded/aria-controls
// pins are replaced by Radix trigger semantics pinned in App.test.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import UserWidget, { initialsFromEmail } from "./UserWidget";

afterEach(() => {
  cleanup();
});

describe("UserWidget", () => {
  it("renders the email when provided", () => {
    render(<UserWidget email="user@example.com" isAdmin={false} />);
    expect(screen.getByText("user@example.com")).toBeTruthy();
    expect(screen.queryByText("Sessão ativa")).toBeNull();
  });

  it("renders the active-session fallback and ? avatar when email is null", () => {
    const { container } = render(<UserWidget email={null} isAdmin={false} />);
    expect(screen.getByText("Sessão ativa")).toBeTruthy();
    expect(container.querySelector(".user-widget-avatar")?.textContent).toBe(
      "?",
    );
  });

  it("shows the Administrador badge iff isAdmin", () => {
    const { rerender } = render(
      <UserWidget email="user@example.com" isAdmin={false} />,
    );
    expect(screen.queryByText("Administrador")).toBeNull();
    rerender(<UserWidget email="user@example.com" isAdmin />);
    expect(screen.getByText("Administrador")).toBeTruthy();
  });

  it("renders the uppercased email initial in the avatar", () => {
    const { container } = render(
      <UserWidget email="alice@example.com" isAdmin={false} />,
    );
    expect(container.querySelector(".user-widget-avatar")?.textContent).toBe(
      "A",
    );
  });

  it("forwards props and ref to its button (Radix Slot trigger)", () => {
    const onClick = vi.fn();
    const ref = createRef<HTMLButtonElement>();
    render(
      <UserWidget
        ref={ref}
        email="user@example.com"
        isAdmin={false}
        aria-haspopup="menu"
        onClick={onClick}
      />,
    );
    const button = screen.getByRole("button", { name: /user@example\.com/ });
    expect(ref.current).toBe(button);
    expect(button.getAttribute("aria-haspopup")).toBe("menu");
    // No self-owned panel wiring: Radix owns expanded/controls.
    expect(button.getAttribute("aria-controls")).toBeNull();
    fireEvent.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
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
