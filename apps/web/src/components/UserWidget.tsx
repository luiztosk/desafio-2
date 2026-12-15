// User widget (Plan 71 §D1, Plan 78 P2-3): header identity button. It is
// the avatar-menu trigger (DropdownMenuTrigger asChild in AccountSheet),
// so it forwards every prop and the ref Radix Slot hands it onto its
// <button>. The email comes from UNVERIFIED claims and is cosmetic
// display only — never sent, logged, or used for any gate.

import { forwardRef } from "react";
import type { ButtonHTMLAttributes } from "react";

interface UserWidgetProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  email: string | null;
  isAdmin: boolean;
}

// First letter of the email local part, uppercased; null/blank -> "?".
// Never throws.
export function initialsFromEmail(email: string | null): string {
  if (email === null) {
    return "?";
  }
  const trimmed = email.trim();
  if (trimmed.length === 0) {
    return "?";
  }
  const localPart = trimmed.split("@")[0];
  if (localPart.length === 0) {
    return "?";
  }
  return localPart.charAt(0).toUpperCase();
}

const UserWidget = forwardRef<HTMLButtonElement, UserWidgetProps>(
  ({ email, isAdmin, ...props }, ref) => {
    return (
      <button
        type="button"
        className="user-widget"
        id="user-widget-toggle"
        ref={ref}
        {...props}
      >
        <span className="user-widget-avatar" aria-hidden="true">
          {initialsFromEmail(email)}
        </span>
        <span className="user-widget-identity">
          <span className="user-widget-email">{email ?? "Sessão ativa"}</span>
          {isAdmin ? <span className="status-badge">Administrador</span> : null}
        </span>
        <span className="user-widget-chevron" aria-hidden="true">
          ⌄
        </span>
      </button>
    );
  },
);

export default UserWidget;
