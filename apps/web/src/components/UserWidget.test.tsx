// @vitest-environment jsdom
// UserWidget contract (Plan 71 §D1, Plan 78 P2-3, Plan 80 FE-1): email
// or active-session fallback, initials avatar, Administrador badge iff
// admin. The interactive widget is now the Sheet trigger: it forwards
// props and ref to its <button> for Radix Slot (asChild), and carries
// no toggle state of its own — Radix owns expanded/controls now for
// the dialog. The static variant (interactive={false}) renders the
// same identity row as a presentational <div> sheet header: no button
// semantics, no chevron, no toggle id, no forwarded button props.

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

  it("renders no fallback for an empty-string email (null-only fallback)", () => {
    // Mutation pin: the fallback is nullish-only (`??`), not
    // falsy-based — "" renders empty (with the ? avatar), never the
    // active-session copy reserved for null.
    const { container } = render(<UserWidget email="" isAdmin={false} />);
    expect(screen.queryByText("Sessão ativa")).toBeNull();
    expect(container.querySelector(".user-widget-email")?.textContent).toBe(
      "",
    );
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
        aria-haspopup="dialog"
        onClick={onClick}
      />,
    );
    const button = screen.getByRole("button", { name: /user@example\.com/ });
    expect(ref.current).toBe(button);
    expect(button.getAttribute("aria-haspopup")).toBe("dialog");
    // Interactive-variant contract pins (mutation hardening): the
    // trigger button is type=button with the toggle id and carries
    // the chevron the static variant must NOT render.
    expect(button.getAttribute("type")).toBe("button");
    expect(button.getAttribute("id")).toBe("user-widget-toggle");
    expect(
      button.querySelector(".user-widget-chevron")?.textContent,
    ).toContain("⌄");
    // No self-owned panel wiring: Radix owns expanded/controls.
    expect(button.getAttribute("aria-controls")).toBeNull();
    fireEvent.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("static variant renders the identity row as a div, not a button", () => {
    const { container } = render(
      <UserWidget email="alice@example.com" isAdmin interactive={false} />,
    );
    const root = container.querySelector(".user-widget-static");
    expect(root).toBeTruthy();
    expect(root?.tagName).toBe("DIV");
    expect(root?.classList.contains("user-widget")).toBe(true);
    expect(screen.queryByRole("button")).toBeNull();
    expect(container.querySelector(".user-widget-chevron")).toBeNull();
    expect(container.querySelector("#user-widget-toggle")).toBeNull();
    expect(document.getElementById("user-widget-toggle")).toBeNull();
    // Identity markup identical to the interactive variant.
    expect(container.querySelector(".user-widget-avatar")?.textContent).toBe(
      "A",
    );
    expect(screen.getByText("alice@example.com")).toBeTruthy();
    expect(screen.getByText("Administrador")).toBeTruthy();
  });

  it("static variant renders the fallback and ? avatar when email is null", () => {
    const { container } = render(
      <UserWidget email={null} isAdmin={false} interactive={false} />,
    );
    const root = container.querySelector(".user-widget-static");
    expect(root?.tagName).toBe("DIV");
    expect(screen.getByText("Sessão ativa")).toBeTruthy();
    expect(container.querySelector(".user-widget-avatar")?.textContent).toBe(
      "?",
    );
    expect(screen.queryByText("Administrador")).toBeNull();
  });

  it("static variant forwards no button props", () => {
    const onClick = vi.fn();
    const { container } = render(
      <UserWidget
        email="user@example.com"
        isAdmin={false}
        interactive={false}
        aria-haspopup="dialog"
        onClick={onClick}
      />,
    );
    const root = container.querySelector(".user-widget-static");
    expect(root?.getAttribute("aria-haspopup")).toBeNull();
    fireEvent.click(root as HTMLElement);
    expect(onClick).not.toHaveBeenCalled();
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
