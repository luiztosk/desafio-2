// Sign-in screen (Plan 55 §D6, adapted from Gabriel's AuthScreen):
// presentational forms for email sign-in and the first-login
// new-password challenge. Invite-only pool: no sign-up form or link
// exists here, ever. Errors render fixed pt-BR copy from App.
//
// The dev-token shim below is statically gated on import.meta.env.DEV:
// Vite constant-folds DEV to false in production builds, so this branch
// (and its copy) is tree-shaken out of dist. Do not "simplify" the gate
// to the devTokenEnabled prop alone.

import { useState } from "react";
import type { FormEvent } from "react";

export type AuthScreenMode = "signIn" | "newPassword";

interface AuthScreenProps {
  mode: AuthScreenMode;
  submitting: boolean;
  error: string | null;
  /** True only when auth is unconfigured outside local dev. */
  authNotConfigured: boolean;
  /** True only in local dev without Cognito config (App-computed). */
  devTokenEnabled: boolean;
  onSignIn: (email: string, password: string) => void;
  onConfirmNewPassword: (newPassword: string) => void;
  onDevToken: (token: string) => void;
}

export default function AuthScreen(props: AuthScreenProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [devToken, setDevToken] = useState("");

  const handleSignIn = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    props.onSignIn(email.trim(), password);
  };

  const handleNewPassword = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    props.onConfirmNewPassword(newPassword);
  };

  const formDisabled = props.submitting || props.authNotConfigured;

  return (
    <section aria-label="Entrar" className="auth-screen">
      <h2>{props.mode === "signIn" ? "Entrar" : "Definir nova senha"}</h2>

      {props.error !== null ? <p role="alert">{props.error}</p> : null}
      {props.authNotConfigured ? (
        <p>Autenticação não configurada.</p>
      ) : null}

      {props.mode === "signIn" ? (
        <form onSubmit={handleSignIn}>
          <div className="field">
            <label htmlFor="sign-in-email">E-mail</label>{" "}
            <input
              id="sign-in-email"
              type="email"
              autoComplete="username"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              disabled={formDisabled}
            />
          </div>
          <div className="field">
            <label htmlFor="sign-in-password">Senha</label>{" "}
            <input
              id="sign-in-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              disabled={formDisabled}
            />
          </div>
          <button type="submit" className="btn-primary" disabled={formDisabled}>
            Entrar
          </button>
        </form>
      ) : (
        <form onSubmit={handleNewPassword}>
          <div className="field">
            <label htmlFor="new-password">Nova senha</label>{" "}
            <input
              id="new-password"
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
              disabled={formDisabled}
            />
          </div>
          <button type="submit" className="btn-primary" disabled={formDisabled}>
            Confirmar nova senha
          </button>
        </form>
      )}

      {import.meta.env.DEV && props.devTokenEnabled ? (
        <div className="field dev-token-block">
          <label htmlFor="dev-token">Token de desenvolvimento (somente local)</label>{" "}
          <input
            id="dev-token"
            type="password"
            autoComplete="off"
            value={devToken}
            onChange={(event) => setDevToken(event.target.value)}
            disabled={props.submitting}
          />{" "}
          <button
            type="button"
            className="btn-secondary"
            onClick={() => props.onDevToken(devToken.trim())}
            disabled={props.submitting || devToken.trim() === ""}
          >
            Usar token de desenvolvimento
          </button>
        </div>
      ) : null}
    </section>
  );
}
