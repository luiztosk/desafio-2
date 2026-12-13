// UNVERIFIED JWT payload decoding for cosmetic UI gating only (Plan 55
// §D5.3/§D6): this never verifies the signature. The gateway and the
// backend are the enforcement; these helpers only decide what the UI
// shows (e.g. the admin invite form). Never throws — any malformation
// yields null/false.

export function decodeIdTokenClaims(
  token: string,
): Record<string, unknown> | null {
  try {
    const segments = token.split(".");
    if (segments.length !== 3) {
      return null;
    }
    const payloadSegment = segments[1];
    if (!payloadSegment) {
      return null;
    }
    const base64 = payloadSegment
      .replace(/-/g, "+")
      .replace(/_/g, "/")
      .padEnd(Math.ceil(payloadSegment.length / 4) * 4, "=");
    const binary = atob(base64);
    const bytes = Uint8Array.from(binary, (ch) => ch.charCodeAt(0));
    const text = new TextDecoder().decode(bytes);
    const parsed: unknown = JSON.parse(text);
    if (
      parsed === null ||
      typeof parsed !== "object" ||
      Array.isArray(parsed)
    ) {
      return null;
    }
    return parsed as Record<string, unknown>;
  } catch {
    return null;
  }
}

/** True iff the claims carry cognito:groups containing "Admins". */
export function hasAdminGroup(
  claims: Record<string, unknown> | null,
): boolean {
  if (claims === null) {
    return false;
  }
  const groups = claims["cognito:groups"];
  return Array.isArray(groups) && groups.includes("Admins");
}

/**
 * The display email claim (cosmetic only, same trust class as
 * hasAdminGroup): the trimmed `email` claim iff it is a non-empty
 * string after trim, else null. Never throws. Never sent or logged.
 */
export function emailFromClaims(
  claims: Record<string, unknown> | null,
): string | null {
  if (claims === null) {
    return null;
  }
  const email = claims["email"];
  if (typeof email !== "string") {
    return null;
  }
  const trimmed = email.trim();
  return trimmed === "" ? null : trimmed;
}

