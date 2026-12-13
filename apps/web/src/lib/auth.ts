// Amplify Auth wrapper (Plan 55 §D3, adapted from Gabriel's lib/auth.ts
// shape). Embedded sign-in only — no sign-up call exists anywhere.
// Errors propagate to the caller for mapping in App; nothing here logs
// credentials or tokens.
//
// Verified against the installed @aws-amplify/auth 6.21.2 /
// @aws-amplify/core 6.19.3 types and dist (2026-12-13):
// - SignInInput is { username, password?, options? } and
//   ConfirmSignInInput is { challengeResponse, options? } — so the
//   new password goes in as `challengeResponse`.
// - CognitoUserPoolConfig has NO region field: Amplify derives the
//   region from the user pool id prefix (getRegionFromUserPoolId in its
//   dist). `cognitoRegion` from runtime config is therefore NOT passed.
// - signOut() accepts an optional input; called with no arguments here.
//
// Memory-only tokens (frozen behavior: reload => sign-in screen, §D3).
// Verified mechanism: the installed DefaultTokenStore persists under
// localStorage keys prefixed "CognitoIdentityServiceProvider." (dist
// tokenProvider/constants.mjs: keys look like
// `CognitoIdentityServiceProvider.<clientId>.<username>.<tokenType>`
// plus `...<clientId>.LastAuthUser`). The installed public configure
// types expose no supported custom/in-memory token-store adapter, so
// the fallback is used: (1) the app never restores a session at boot
// and only calls fetchAuthSession after an explicit in-page sign-in,
// holding the ID token in React state; (2) sign-out/401 clears via
// Amplify signOut plus prefix-scoped cleanup; (3) at configure time any
// persisted keys under ONLY that verified prefix are removed, so a
// reload can never resurrect a session.
// Residual (accepted, Plan 55 §D3/R2): within a page session after an
// explicit sign-in, Amplify's own store writes under that prefix until
// sign-out, session-expired handling, or the next load's configure-time
// cleanup. Tokens never survive a reload into app state.

import { Amplify } from "aws-amplify";
import {
  confirmSignIn,
  fetchAuthSession,
  signIn,
  signOut,
} from "@aws-amplify/auth";
import { appConfig } from "./app-config";
import { routeSignIn } from "./auth-steps";
import type { SignInRoute } from "./auth-steps";

/** Verified Amplify auth storage prefix (see header comment). */
const AUTH_STORAGE_PREFIX = "CognitoIdentityServiceProvider";

let configured = false;

/**
 * Removes ONLY persisted Amplify auth keys (verified prefix above) from
 * localStorage. Scoped strictly to that prefix; no other app keys exist
 * in this app, and nothing else is touched.
 */
function clearPersistedAmplifyAuthKeys(): void {
  try {
    if (typeof window === "undefined") {
      return;
    }
    const storage = window.localStorage;
    if (!storage) {
      return;
    }
    const prefix = `${AUTH_STORAGE_PREFIX}.`;
    const doomed: string[] = [];
    for (let i = 0; i < storage.length; i += 1) {
      const key = storage.key(i);
      if (key !== null && key.startsWith(prefix)) {
        doomed.push(key);
      }
    }
    for (const key of doomed) {
      storage.removeItem(key);
    }
  } catch {
    // Storage unavailable (privacy mode etc.): boot still never
    // restores a session, so the memory-only contract holds.
  }
}

/**
 * Configures Amplify once, only when runtime config carries both the
 * pool id and client id. Also wipes any persisted Amplify auth keys so
 * a reload starts at the sign-in screen (see header comment).
 */
export function configureAuth(): void {
  const userPoolId = appConfig.cognitoUserPoolId;
  const userPoolClientId = appConfig.cognitoUserPoolClientId;
  if (!appConfig.configured || !userPoolId || !userPoolClientId || configured) {
    return;
  }
  Amplify.configure({
    Auth: {
      Cognito: {
        userPoolId,
        userPoolClientId,
        signUpVerificationMethod: "code",
      },
    },
  });
  configured = true;
  clearPersistedAmplifyAuthKeys();
}

/** Signs in with email + password and routes the result (§D3). */
export async function signInWithEmail(
  email: string,
  password: string,
): Promise<SignInRoute> {
  configureAuth();
  const result = await signIn({ username: email, password });
  return routeSignIn(result);
}

/** Answers the new-password challenge and re-routes the result (§D3). */
export async function confirmNewPassword(
  newPassword: string,
): Promise<SignInRoute> {
  configureAuth();
  const result = await confirmSignIn({ challengeResponse: newPassword });
  return routeSignIn(result);
}

/** Current ID token string from Amplify's session, or null when absent. */
export async function fetchIdToken(): Promise<string | null> {
  const session = await fetchAuthSession();
  return session.tokens?.idToken?.toString() ?? null;
}

/** Best-effort sign-out: local sign-out must always succeed. */
export async function signOutUser(): Promise<void> {
  try {
    await signOut();
  } catch {
    // Swallowed: the caller clears local state unconditionally.
  }
  clearPersistedAmplifyAuthKeys();
}
