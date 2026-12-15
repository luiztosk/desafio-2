// Runtime configuration (Plan 55 §D3, Plan 54 P0-3): values come from
// window.__APP_CONFIG__ (public/config.js, written at deploy) with a
// build-time import.meta.env fallback for local dev only. All values are
// public identifiers — never secrets. This module is pure/testable:
// resolveAppConfig takes plain records and performs no I/O.

export interface AppConfig {
  cognitoUserPoolId: string | null;
  cognitoUserPoolClientId: string | null;
  cognitoRegion: string | null;
  buyerApiBaseUrl: string | null;
  /** WS progress endpoint base (Plan 67 S5c); null keeps WS disabled. */
  wsUrl: string | null;
  publicSignUpEnabled: boolean;
  configured: boolean;
}

declare global {
  interface Window {
    __APP_CONFIG__?: Record<string, string | undefined>;
  }
}

type ConfigRecord = Record<string, string | undefined>;

function pickValue(
  runtime: ConfigRecord,
  buildEnv: ConfigRecord,
  key: string,
): string | null {
  const fromRuntime = runtime[key]?.trim();
  if (fromRuntime) {
    return fromRuntime;
  }
  const fromBuild = buildEnv[key]?.trim();
  return fromBuild ? fromBuild : null;
}

/**
 * Resolution per key: runtime value (trimmed, non-empty) wins, else the
 * build-env value (trimmed, non-empty), else unset (null).
 * `configured` is true only when both pool id and client id are present.
 * `publicSignUpEnabled` is true only for the exact resolved value "true"
 * (the pool is invite-only, so the UI never renders sign-up regardless).
 * `wsUrl` resolves from `VITE_WS_URL` the same way and never affects
 * `configured`; unset keeps the WS progress client silently disabled.
 */
export function resolveAppConfig(
  runtime: ConfigRecord,
  buildEnv: ConfigRecord,
): AppConfig {
  const cognitoUserPoolId = pickValue(
    runtime,
    buildEnv,
    "VITE_COGNITO_USER_POOL_ID",
  );
  const cognitoUserPoolClientId = pickValue(
    runtime,
    buildEnv,
    "VITE_COGNITO_USER_POOL_CLIENT_ID",
  );
  const cognitoRegion = pickValue(runtime, buildEnv, "VITE_COGNITO_REGION");
  const buyerApiBaseUrl = pickValue(
    runtime,
    buildEnv,
    "VITE_BUYER_API_BASE_URL",
  );
  const wsUrl = pickValue(runtime, buildEnv, "VITE_WS_URL");
  const publicSignUpEnabled =
    pickValue(runtime, buildEnv, "VITE_PUBLIC_SIGNUP_ENABLED") === "true";

  return {
    cognitoUserPoolId,
    cognitoUserPoolClientId,
    cognitoRegion,
    buyerApiBaseUrl,
    wsUrl,
    publicSignUpEnabled,
    configured: cognitoUserPoolId !== null && cognitoUserPoolClientId !== null,
  };
}

const runtimeConfig: ConfigRecord =
  typeof window !== "undefined" ? (window.__APP_CONFIG__ ?? {}) : {};

export const appConfig: AppConfig = resolveAppConfig(
  runtimeConfig,
  import.meta.env ?? {},
);
