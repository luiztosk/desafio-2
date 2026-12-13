import { describe, expect, it } from "vitest";
import {
  NEW_PASSWORD_REQUIRED_STEP,
  routeSignIn,
} from "./auth-steps";

describe("routeSignIn", () => {
  it("routes a completed sign-in to signedIn", () => {
    expect(
      routeSignIn({ isSignedIn: true, nextStep: { signInStep: "DONE" } }),
    ).toEqual({ kind: "signedIn" });
  });

  it("routes the new-password challenge to newPasswordRequired", () => {
    expect(
      routeSignIn({
        isSignedIn: false,
        nextStep: { signInStep: NEW_PASSWORD_REQUIRED_STEP },
      }),
    ).toEqual({ kind: "newPasswordRequired" });
  });

  it("returns an unsupported step by name", () => {
    expect(
      routeSignIn({
        isSignedIn: false,
        nextStep: { signInStep: "CONFIRM_SIGN_IN_WITH_TOTP_CODE" },
      }),
    ).toEqual({ kind: "unsupported", step: "CONFIRM_SIGN_IN_WITH_TOTP_CODE" });
  });

  it("treats a missing nextStep as unsupported UNKNOWN_STEP", () => {
    expect(routeSignIn({ isSignedIn: false })).toEqual({
      kind: "unsupported",
      step: "UNKNOWN_STEP",
    });
    expect(routeSignIn({ isSignedIn: false, nextStep: null })).toEqual({
      kind: "unsupported",
      step: "UNKNOWN_STEP",
    });
    expect(
      routeSignIn({ isSignedIn: false, nextStep: {} }),
    ).toEqual({ kind: "unsupported", step: "UNKNOWN_STEP" });
  });
});
