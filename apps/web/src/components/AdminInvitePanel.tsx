// Admin invite panel (Plan 55 §D5.3): cosmetic gate only — App renders
// this solely for signed-in admins; the backend 403/401 is the truth.
// Outcomes use fixed pt-BR copy; raw server JSON never renders here.
// This component never logs the email or the token (no console calls).

import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError, createInvite } from "../apiClient";

interface AdminInvitePanelProps {
  token: string;
  /** App-level error routing: 401 expires the session, others banner. */
  onError: (error: ApiError) => void;
}

interface PanelMessage {
  kind: "success" | "error";
  text: string;
}

const GENERIC_ERROR = "Algo deu errado. Tente novamente.";

export default function AdminInvitePanel(props: AdminInvitePanelProps) {
  const [email, setEmail] = useState("");
  const [admin, setAdmin] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [message, setMessage] = useState<PanelMessage | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) {
      return;
    }
    setSubmitting(true);
    setMessage(null);
    try {
      const response = await createInvite(props.token, {
        email: email.trim(),
        admin,
      });
      if (response.status === "invited") {
        setMessage({ kind: "success", text: "Convite enviado." });
      } else if (response.status === "invite_resent") {
        setMessage({ kind: "success", text: "Convite reenviado." });
      } else {
        setMessage({ kind: "error", text: GENERIC_ERROR });
      }
    } catch (caught) {
      const apiError =
        caught instanceof ApiError ? caught : new ApiError(0);
      if (apiError.status === 401) {
        // Session-expired flow lives in App (§D6).
        props.onError(apiError);
        return;
      }
      if (apiError.status === 403) {
        setMessage({
          kind: "error",
          text: "Você não tem permissão para convidar usuários.",
        });
      } else if (apiError.status === 422) {
        setMessage({ kind: "error", text: "E-mail inválido." });
      } else {
        setMessage({ kind: "error", text: GENERIC_ERROR });
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section
      aria-label="Convidar usuário"
      style={{ flex: "1 1 280px", minWidth: 260 }}
    >
      <h2>Convidar usuário</h2>
      <form onSubmit={handleSubmit}>
        <div style={{ marginBottom: 12 }}>
          <label htmlFor="invite-email">E-mail</label>{" "}
          <input
            id="invite-email"
            type="email"
            autoComplete="off"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            disabled={submitting}
          />
        </div>
        <div style={{ marginBottom: 12 }}>
          <label htmlFor="invite-admin">
            <input
              id="invite-admin"
              type="checkbox"
              checked={admin}
              onChange={(event) => setAdmin(event.target.checked)}
              disabled={submitting}
            />{" "}
            Tornar administrador
          </label>
        </div>
        <button
          type="submit"
          disabled={submitting || email.trim() === ""}
        >
          Enviar convite
        </button>
      </form>
      <div aria-live="polite">
        {message !== null ? (
          <p role={message.kind === "error" ? "alert" : undefined}>
            {message.text}
          </p>
        ) : null}
      </div>
    </section>
  );
}
