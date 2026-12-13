import { describe, expect, it } from "vitest";
import {
  decodeIdTokenClaims,
  hasAdminGroup,
} from "./id-token";

function base64url(text: string): string {
  return btoa(text)
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/g, "");
}

function makeToken(payload: unknown): string {
  const header = base64url(JSON.stringify({ alg: "none", typ: "JWT" }));
  const body = base64url(JSON.stringify(payload));
  return `${header}.${body}.test-signature`;
}

describe("decodeIdTokenClaims + hasAdminGroup", () => {
  it("detects the Admins group", () => {
    const claims = decodeIdTokenClaims(
      makeToken({ "cognito:groups": ["Admins"], email: "root@example.com" }),
    );
    expect(claims).not.toBeNull();
    expect(hasAdminGroup(claims)).toBe(true);
  });

  it("returns false for groups without Admins", () => {
    const claims = decodeIdTokenClaims(
      makeToken({ "cognito:groups": ["Users", "Editors"] }),
    );
    expect(hasAdminGroup(claims)).toBe(false);
  });

  it("returns false when the groups claim is missing or not an array", () => {
    expect(hasAdminGroup(decodeIdTokenClaims(makeToken({ sub: "1" })))).toBe(
      false,
    );
    expect(
      hasAdminGroup(
        decodeIdTokenClaims(makeToken({ "cognito:groups": "Admins" })),
      ),
    ).toBe(false);
    expect(hasAdminGroup(null)).toBe(false);
  });

  it("returns null without throwing on malformed tokens", () => {
    expect(decodeIdTokenClaims("")).toBeNull();
    expect(decodeIdTokenClaims("one-segment")).toBeNull();
    expect(decodeIdTokenClaims("two.segments")).toBeNull();
    expect(decodeIdTokenClaims("a.!!!.c")).toBeNull();
    expect(decodeIdTokenClaims(`${base64url("{}")}.${base64url("not json")}.sig`)).toBeNull();
    expect(decodeIdTokenClaims(makeToken("just-a-string"))).toBeNull();
    expect(decodeIdTokenClaims(makeToken([1, 2, 3]))).toBeNull();
  });
});
