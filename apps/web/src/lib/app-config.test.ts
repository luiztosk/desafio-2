import { describe, expect, it } from "vitest";
import { resolveAppConfig } from "./app-config";

describe("resolveAppConfig", () => {
  it("prefers runtime values over build env", () => {
    const config = resolveAppConfig(
      {
        VITE_COGNITO_USER_POOL_ID: "runtime-pool",
        VITE_BUYER_API_BASE_URL: "https://runtime.example/api",
      },
      {
        VITE_COGNITO_USER_POOL_ID: "build-pool",
        VITE_COGNITO_USER_POOL_CLIENT_ID: "build-client",
        VITE_BUYER_API_BASE_URL: "https://build.example/api",
      },
    );
    expect(config.cognitoUserPoolId).toBe("runtime-pool");
    expect(config.cognitoUserPoolClientId).toBe("build-client");
    expect(config.buyerApiBaseUrl).toBe("https://runtime.example/api");
  });

  it("falls back to build env when runtime is empty or whitespace", () => {
    const config = resolveAppConfig(
      {
        VITE_COGNITO_USER_POOL_ID: "   ",
        VITE_COGNITO_REGION: "",
      },
      {
        VITE_COGNITO_USER_POOL_ID: "build-pool",
        VITE_COGNITO_REGION: "sa-east-1",
      },
    );
    expect(config.cognitoUserPoolId).toBe("build-pool");
    expect(config.cognitoRegion).toBe("sa-east-1");
  });

  it("trims resolved values", () => {
    const config = resolveAppConfig(
      { VITE_COGNITO_USER_POOL_ID: "  padded-pool  " },
      {},
    );
    expect(config.cognitoUserPoolId).toBe("padded-pool");
  });

  it("reports unset values as nulls and configured false", () => {
    const config = resolveAppConfig({}, {});
    expect(config).toEqual({
      cognitoUserPoolId: null,
      cognitoUserPoolClientId: null,
      cognitoRegion: null,
      buyerApiBaseUrl: null,
      wsUrl: null,
      publicSignUpEnabled: false,
      configured: false,
    });
  });

  it("resolves wsUrl from VITE_WS_URL: runtime wins, build fallback, whitespace unset", () => {
    expect(
      resolveAppConfig(
        { VITE_WS_URL: "runtime-ws.example/prod" },
        { VITE_WS_URL: "build-ws.example/prod" },
      ).wsUrl,
    ).toBe("runtime-ws.example/prod");
    expect(
      resolveAppConfig(
        { VITE_WS_URL: "   " },
        { VITE_WS_URL: "build-ws.example/prod" },
      ).wsUrl,
    ).toBe("build-ws.example/prod");
    expect(
      resolveAppConfig({ VITE_WS_URL: "  padded.example/prod  " }, {}).wsUrl,
    ).toBe("padded.example/prod");
    expect(resolveAppConfig({}, {}).wsUrl).toBeNull();
    // wsUrl never affects the cognito `configured` gate.
    expect(
      resolveAppConfig({ VITE_WS_URL: "ws.example/prod" }, {}).configured,
    ).toBe(false);
  });

  it("is configured only when pool id and client id are both present", () => {
    expect(
      resolveAppConfig(
        { VITE_COGNITO_USER_POOL_ID: "pool" },
        { VITE_COGNITO_USER_POOL_CLIENT_ID: "client" },
      ).configured,
    ).toBe(true);
    expect(
      resolveAppConfig({ VITE_COGNITO_USER_POOL_ID: "pool" }, {}).configured,
    ).toBe(false);
    expect(
      resolveAppConfig({ VITE_COGNITO_USER_POOL_CLIENT_ID: "client" }, {})
        .configured,
    ).toBe(false);
  });

  it("parses publicSignUpEnabled strictly from the exact string 'true'", () => {
    expect(
      resolveAppConfig({ VITE_PUBLIC_SIGNUP_ENABLED: "true" }, {})
        .publicSignUpEnabled,
    ).toBe(true);
    expect(
      resolveAppConfig({ VITE_PUBLIC_SIGNUP_ENABLED: "false" }, {})
        .publicSignUpEnabled,
    ).toBe(false);
    expect(
      resolveAppConfig({ VITE_PUBLIC_SIGNUP_ENABLED: "True" }, {})
        .publicSignUpEnabled,
    ).toBe(false);
    expect(
      resolveAppConfig({ VITE_PUBLIC_SIGNUP_ENABLED: "1" }, {})
        .publicSignUpEnabled,
    ).toBe(false);
    expect(resolveAppConfig({}, {}).publicSignUpEnabled).toBe(false);
    // Runtime wins for the flag too; a whitespace runtime falls back.
    expect(
      resolveAppConfig(
        { VITE_PUBLIC_SIGNUP_ENABLED: "false" },
        { VITE_PUBLIC_SIGNUP_ENABLED: "true" },
      ).publicSignUpEnabled,
    ).toBe(false);
    expect(
      resolveAppConfig(
        { VITE_PUBLIC_SIGNUP_ENABLED: "  " },
        { VITE_PUBLIC_SIGNUP_ENABLED: "true" },
      ).publicSignUpEnabled,
    ).toBe(true);
  });
});
