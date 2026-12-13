"""Cognito JWT authorizer for the buyer API.

Verifies ID tokens issued by the Cognito User Pool (Plan 55 §D2: the
login JWT is the ID token — it carries ``aud``, ``cognito:groups``,
and ``token_use == "id"``; access tokens are rejected here). In
production the JWKS are fetched from Cognito and cached; here the
verifier is pluggable so the function can be unit-tested without AWS.
"""

from collections.abc import Callable
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared_python.schemas import InvocationState

bearer_scheme = HTTPBearer(auto_error=False)

# Module-level singletons for FastAPI Depends defaults (ruff B008).
_CREDENTIALS_DEPENDS = Depends(bearer_scheme)


class CognitoAuthorizer:
    """Verifies Cognito ID/access tokens.

    `verify_fn` is injected for testing; in production it fetches the Cognito
    JWKS (https://cognito-idp.<region>.amazonaws.com/<user_pool_id>/.well-known/jwks.json),
    selects the key by `kid`, and validates signature + exp + iss + aud.
    """

    def __init__(
        self,
        user_pool_id: str,
        region: str,
        app_client_id: str,
        verify_fn: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self.user_pool_id = user_pool_id
        self.region = region
        self.app_client_id = app_client_id
        self._verify = verify_fn or self._default_verify

    def _default_verify(self, token: str) -> dict[str, Any]:
        # Production implementation: fetch JWKS, verify signature/iss/aud/exp.
        # Requires network access to Cognito; kept out of the hot path here.
        raise NotImplementedError("Wire a real Cognito JWKS verifier for production.")

    def __call__(
        self, credentials: HTTPAuthorizationCredentials = _CREDENTIALS_DEPENDS
    ) -> dict[str, Any]:
        if credentials is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            claims = self._verify(credentials.credentials)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid token: {exc}",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        # Plan 55 §D2 pin: only ID tokens are login tokens. Placed here
        # (not in the production verifier) so the fake-verify test seam
        # covers it on every route using this dependency.
        if claims.get("token_use") != "id":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return claims


_AUTH_DEPENDS = Depends(CognitoAuthorizer("", "", ""))


def require_auth(claims: dict[str, Any] = _AUTH_DEPENDS) -> dict[str, Any]:
    """FastAPI dependency: returns Cognito claims or raises 401."""
    return claims


def build_invocation_state(
    claims: dict[str, Any],
    task_id: str,
    postal_code: str | None,
    shipping_method: str | None,
    customer_profile: dict | None,
    remaining_credits: int,
) -> InvocationState:
    """Construct a validated InvocationState from Cognito claims + request data.

    The `sub` claim maps to `user_id`. Postal code/shipping come from the request
    (or DynamoDB user-settings), never from the token.
    """
    return InvocationState(
        user_id=claims.get("sub", "anonymous"),
        task_id=task_id,
        user_postal_code=postal_code,
        shipping_method=shipping_method,
        customer_profile=customer_profile or {},
        usage_limits={"remaining_credits": remaining_credits},
    )
