import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("aws-amplify", () => ({
  Amplify: { configure: vi.fn() },
}));

vi.mock("@aws-amplify/auth", () => ({
  signIn: vi.fn(),
  confirmSignIn: vi.fn(),
  fetchAuthSession: vi.fn(),
  signOut: vi.fn(),
}));

import { Amplify } from "aws-amplify";
import {
  confirmSignIn,
  fetchAuthSession,
  signIn,
  signOut,
} from "@aws-amplify/auth";
import {
  configureAuth,
  confirmNewPassword,
  fetchIdToken,
  signInWithEmail,
  signOutUser,
} from "./auth";

// Loose mock handles: the wrapper's contract is the call shape and the
// routed result, so tests assert those without fixture-typing gymnastics.
interface MockFn {
  mockResolvedValue: (value: unknown) => void;
  mockRejectedValue: (error: unknown) => void;
  mock: { calls: unknown[][] };
}

const mockedSignIn = signIn as unknown as MockFn;
const mockedConfirmSignIn = confirmSignIn as unknown as MockFn;
const mockedFetchAuthSession = fetchAuthSession as unknown as MockFn;
const mockedSignOut = signOut as unknown as MockFn;
const mockedConfigure = Amplify.configure as unknown as MockFn;

beforeEach(() => {
  vi.clearAllMocks();
});

describe("signInWithEmail", () => {
  it("calls Amplify signIn with username/password and routes signedIn", async () => {
    mockedSignIn.mockResolvedValue({
      isSignedIn: true,
      nextStep: { signInStep: "DONE" },
    });
    const route = await signInWithEmail("person@example.com", "secret");
    expect(mockedSignIn.mock.calls).toEqual([
      [{ username: "person@example.com", password: "secret" }],
    ]);
    expect(route).toEqual({ kind: "signedIn" });
  });

  it("routes the new-password challenge", async () => {
    mockedSignIn.mockResolvedValue({
      isSignedIn: false,
      nextStep: {
        signInStep: "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED",
      },
    });
    const route = await signInWithEmail("person@example.com", "temp");
    expect(route).toEqual({ kind: "newPasswordRequired" });
  });

  it("routes unsupported steps by name", async () => {
    mockedSignIn.mockResolvedValue({
      isSignedIn: false,
      nextStep: { signInStep: "CONFIRM_SIGN_IN_WITH_TOTP_CODE" },
    });
    const route = await signInWithEmail("person@example.com", "pw");
    expect(route).toEqual({
      kind: "unsupported",
      step: "CONFIRM_SIGN_IN_WITH_TOTP_CODE",
    });
  });
});

describe("confirmNewPassword", () => {
  it("sends the new password as challengeResponse and routes", async () => {
    mockedConfirmSignIn.mockResolvedValue({
      isSignedIn: true,
      nextStep: { signInStep: "DONE" },
    });
    const route = await confirmNewPassword("new-secret");
    expect(mockedConfirmSignIn.mock.calls).toEqual([
      [{ challengeResponse: "new-secret" }],
    ]);
    expect(route).toEqual({ kind: "signedIn" });
  });
});

describe("fetchIdToken", () => {
  it("extracts the ID token string", async () => {
    mockedFetchAuthSession.mockResolvedValue({
      tokens: {
        accessToken: { toString: () => "access" },
        idToken: { toString: () => "id-token-value" },
      },
    });
    await expect(fetchIdToken()).resolves.toBe("id-token-value");
  });

  it("returns null when the session has no ID token", async () => {
    mockedFetchAuthSession.mockResolvedValue({ tokens: undefined });
    await expect(fetchIdToken()).resolves.toBeNull();
    mockedFetchAuthSession.mockResolvedValue({
      tokens: { accessToken: { toString: () => "access" } },
    });
    await expect(fetchIdToken()).resolves.toBeNull();
  });
});

describe("signOutUser", () => {
  it("swallows Amplify errors so local sign-out always succeeds", async () => {
    mockedSignOut.mockRejectedValue(new Error("network down"));
    await expect(signOutUser()).resolves.toBeUndefined();
  });
});

describe("configureAuth", () => {
  it("does not call Amplify.configure when unconfigured (node env)", () => {
    configureAuth();
    expect(mockedConfigure.mock.calls).toEqual([]);
  });
});
