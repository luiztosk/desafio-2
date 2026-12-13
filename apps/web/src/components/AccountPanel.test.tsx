// @vitest-environment jsdom
// AccountPanel contract (Plan 58 §D2): email line or the active-session
// fallback, Administrador badge iff admin, sole sign-out control.

import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import AccountPanel from "./AccountPanel";

afterEach(() => {
  cleanup();
});

describe("AccountPanel", () => {
  it("renders the email when provided", () => {
    render(
      <AccountPanel
        email="user@example.com"
        isAdmin={false}
        onSignOut={vi.fn()}
      />,
    );
    expect(screen.getByText("user@example.com")).toBeTruthy();
    expect(screen.queryByText("Sessão ativa")).toBeNull();
  });

  it("renders the active-session fallback when email is null", () => {
    render(<AccountPanel email={null} isAdmin={false} onSignOut={vi.fn()} />);
    expect(screen.getByText("Sessão ativa")).toBeTruthy();
  });

  it("shows the Administrador badge iff isAdmin", () => {
    const { rerender } = render(
      <AccountPanel email={null} isAdmin={false} onSignOut={vi.fn()} />,
    );
    expect(screen.queryByText("Administrador")).toBeNull();
    rerender(<AccountPanel email={null} isAdmin onSignOut={vi.fn()} />);
    expect(screen.getByText("Administrador")).toBeTruthy();
  });

  it("calls onSignOut exactly once when the sign-out button is clicked", () => {
    const onSignOut = vi.fn();
    render(
      <AccountPanel email={null} isAdmin={false} onSignOut={onSignOut} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Sair" }));
    expect(onSignOut).toHaveBeenCalledTimes(1);
  });
});
