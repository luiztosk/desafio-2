// User widget (Plan 71 §D1): header identity button that toggles the
// side panel. The email comes from UNVERIFIED claims and is cosmetic
// display only — never sent, logged, or used for any gate.

interface UserWidgetProps {
  email: string | null;
  isAdmin: boolean;
  open: boolean;
  onToggle: () => void;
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

export default function UserWidget({
  email,
  isAdmin,
  open,
  onToggle,
}: UserWidgetProps) {
  return (
    <button
      type="button"
      className="user-widget"
      id="user-widget-toggle"
      aria-expanded={open}
      aria-controls="side-panel"
      onClick={onToggle}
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
}
