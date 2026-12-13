// Pure sign-in routing (Plan 55 §D3, Gabriel auth-steps pattern): every
// Amplify signIn/confirmSignIn result is routed through this function.
// No MFA/TOTP branch — the pool ships with MFA off, so any other step is
// a named "unsupported" error, never swallowed. No Amplify imports here,
// so this stays unit-testable in plain node.

export const NEW_PASSWORD_REQUIRED_STEP =
  "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED";

/** Structural shape of an Amplify sign-in result (what routing needs). */
export interface SignInResultLike {
  isSignedIn: boolean;
  nextStep?: { signInStep?: string } | null;
}

export type SignInRoute =
  | { kind: "signedIn" }
  | { kind: "newPasswordRequired" }
  | { kind: "unsupported"; step: string };

export function routeSignIn(result: SignInResultLike): SignInRoute {
  if (result.isSignedIn) {
    return { kind: "signedIn" };
  }
  const step = result.nextStep?.signInStep;
  if (step === NEW_PASSWORD_REQUIRED_STEP) {
    return { kind: "newPasswordRequired" };
  }
  return { kind: "unsupported", step: step ?? "UNKNOWN_STEP" };
}
