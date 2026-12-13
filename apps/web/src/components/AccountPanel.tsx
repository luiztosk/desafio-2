// Account panel body (Plan 58 §D2): the signed-in identity line, the
// admin badge, and the single sign-out control. The email comes from
// UNVERIFIED claims and is cosmetic display only — never sent, logged,
// or used for any gate.

interface AccountPanelProps {
  email: string | null;
  isAdmin: boolean;
  onSignOut: () => void;
}

export default function AccountPanel({
  email,
  isAdmin,
  onSignOut,
}: AccountPanelProps) {
  return (
    <div>
      <p className="account-email">{email ?? "Sessão ativa"}</p>
      {isAdmin ? <span className="status-badge">Administrador</span> : null}
      <p>
        <button type="button" className="btn-secondary" onClick={onSignOut}>
          Sair
        </button>
      </p>
    </div>
  );
}
