# PRODUCTION entrypoint (Plan 45 D2; Plan 52 D3/D4). Composition
# root: real Cognito JWKS + paid-tools wiring; no fakes. Loader
# runs before every buyer_api import (signer reads env at import).
import os


def _load_seller_address() -> None:
    if os.environ.get("SELLER_ADDRESS"):
        return
    if not os.environ.get("SELLER_ADDRESS_SECRET_ARN"):
        raise RuntimeError(
            "SELLER_ADDRESS unset and SELLER_ADDRESS_SECRET_ARN unset")
    import boto3

    try:
        value = boto3.client("secretsmanager").get_secret_value(
            SecretId=os.environ["SELLER_ADDRESS_SECRET_ARN"]
        ).get("SecretString")
    except Exception as exc:
        raise RuntimeError(
            "fetch SELLER_ADDRESS from SELLER_ADDRESS_SECRET_ARN failed"
        ) from exc
    if not value:
        raise RuntimeError(
            "no SecretString for SELLER_ADDRESS from "
            "SELLER_ADDRESS_SECRET_ARN")
    os.environ["SELLER_ADDRESS"] = value


_load_seller_address()

import jwt
from jwt import PyJWKClient

from buyer_api.hooks import BudgetGuardCore
from buyer_api.invites import InviteInvalidParameter
from buyer_api.main import create_app
from buyer_api.paid import (
    HttpxSellerTransport,
    InMemoryMismatchRecorder,
    PaidCallExecutor,
)
from buyer_api.signer import Signer, derive_payer_address
from buyer_api.tools import PaidTools
from buyer_api.turn_runner import StrandsTurnRunner

_jwks_client = None


def _verify_fn(token: str) -> dict:  # verify_fn contract: auth.py:35
    global _jwks_client
    region = os.environ["AWS_REGION"]
    pool_id = os.environ["COGNITO_USER_POOL_ID"]
    client_id = os.environ["COGNITO_USER_POOL_CLIENT_ID"]
    issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool_id}"
    if _jwks_client is None:
        _jwks_client = PyJWKClient(f"{issuer}/.well-known/jwks.json")
    signing_key = _jwks_client.get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        issuer=issuer,
        audience=client_id,
        options={"require": ["exp", "iss", "aud"]},
    )


def _tools_factory(request):
    signer = Signer()
    executor = PaidCallExecutor(
        guard_core=BudgetGuardCore(request.ledger),
        signer=signer,
        transport=HttpxSellerTransport(os.environ["SELLER_API_URL"]),
        recorder=InMemoryMismatchRecorder(),
        payer=derive_payer_address(key_id=signer.key_id),
    )
    tools = PaidTools(executor)
    return [
        tools.aggregator_coupons,
        tools.store_applicable_coupons,
        tools.shipping_quotes,
    ]


def _cognito_error_code(exc: Exception) -> str:
    """Best-effort Cognito ``Error.Code`` from a boto3-style exception."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return ""
    error = response.get("Error")
    if not isinstance(error, dict):
        return ""
    return str(error.get("Code") or "")


class _BotoCognitoAdmin:
    """Production ``CognitoAdmin`` seam (Plan 55 §D5.1/D5.2).

    Cognito-generated invite only: create never passes ``Password=``
    (and no ``MessageAction`` — the frozen call shape omits it, so the
    default sends the invitation). ``UsernameExistsException`` maps to
    ``"exists"``; ``InvalidParameterException`` surfaces as the typed
    ``InviteInvalidParameter`` the endpoint maps to a generic 422.
    """

    def __init__(self, client, user_pool_id: str) -> None:
        self._client = client
        self._user_pool_id = user_pool_id

    def _call(self, method_name: str, **kwargs):
        try:
            return getattr(self._client, method_name)(**kwargs)
        except Exception as exc:
            if _cognito_error_code(exc) == "InvalidParameterException":
                raise InviteInvalidParameter("invalid invite parameter") from exc
            raise

    def create_user(self, email: str) -> str:
        try:
            self._call(
                "admin_create_user",
                UserPoolId=self._user_pool_id,
                Username=email,
                UserAttributes=[
                    {"Name": "email", "Value": email},
                    {"Name": "email_verified", "Value": "true"},
                ],
                DesiredDeliveryMediums=["EMAIL"],
            )
        except InviteInvalidParameter:
            raise
        except Exception as exc:
            if _cognito_error_code(exc) == "UsernameExistsException":
                return "exists"
            raise
        return "created"

    def reset_password(self, email: str) -> None:
        self._call(
            "admin_reset_user_password",
            UserPoolId=self._user_pool_id,
            Username=email,
        )

    def add_to_group(self, email: str, group: str) -> None:
        self._call(
            "admin_add_user_to_group",
            UserPoolId=self._user_pool_id,
            Username=email,
            GroupName=group,
        )


def _build_cognito_admin() -> _BotoCognitoAdmin:
    """Build the production seam; boto3 imported lazily, client only."""
    import boto3  # lazy: composition root only (signer.py precedent)

    client = boto3.client(
        "cognito-idp", region_name=os.environ.get("AWS_REGION") or None
    )
    return _BotoCognitoAdmin(
        client, os.environ.get("COGNITO_USER_POOL_ID") or ""
    )


app = create_app(
    verify_fn=_verify_fn,
    turn_runner=StrandsTurnRunner(tools_factory=_tools_factory),
    cognito_admin=_build_cognito_admin(),
)

from mangum import Mangum

handler = Mangum(app)
