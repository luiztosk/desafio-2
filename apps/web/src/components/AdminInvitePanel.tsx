// Admin invite panel (Plan 55 §D5.3): cosmetic gate only — App renders
// this solely for signed-in admins; the backend 403/401 is the truth.
// Outcomes use fixed pt-BR copy; raw server JSON never renders here.
// This component never logs the email or the token (no console calls).
//
// Plan 78 P2-3 (ACC-115, state-persistence law §7.1): the invite draft
// lives in useInviteState, owned ABOVE the Sheet by AccountSheet, so
// closing/reopening the Sheet keeps the typed email/admin flag.
// AdminInvitePanel itself is a controlled presentational component.

import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError, createInvite } from "../apiClient";

interface UseInviteStateArgs {
  token: string;
  /** App-level error routing: 401 expires the session, others banner. */
  onError: (error: ApiError) => void;
}

interface PanelMessage {
  kind: "success" | "error";
  text: string;
}

const GENERIC_ERROR = "Algo deu errado. Tente novamente.";

export function useInviteState({ token, onError }: UseInviteStateArgs) {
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
      const response = await createInvite(token, {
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
        onError(apiError);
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

  return { email, setEmail, admin, setAdmin, submitting, message, handleSubmit };
}

type AdminInvitePanelState = ReturnType<typeof useInviteState>;

interface AdminInvitePanelProps {
  state: AdminInvitePanelState;
}

export default function AdminInvitePanel({ state }: AdminInvitePanelProps) {
  const { email, setEmail, admin, setAdmin, submitting, message, handleSubmit } =
    state;

  return (
    <>
      <form onSubmit={handleSubmit}>
        <div className="field">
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
        <div className="field">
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
          className="btn-primary"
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
    </>
  );
}
