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
from buyer_api.main import create_app
from buyer_api.paid import (
    HttpxSellerTransport,
    InMemoryMismatchRecorder,
    PaidCallExecutor,
)
from buyer_api.signer import Signer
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
    executor = PaidCallExecutor(
        guard_core=BudgetGuardCore(request.ledger),
        signer=Signer(),
        transport=HttpxSellerTransport(os.environ["SELLER_API_URL"]),
        recorder=InMemoryMismatchRecorder(),
    )
    tools = PaidTools(executor)
    return [
        tools.aggregator_coupons,
        tools.store_applicable_coupons,
        tools.shipping_quotes,
    ]


app = create_app(
    verify_fn=_verify_fn,
    turn_runner=StrandsTurnRunner(tools_factory=_tools_factory),
)

from mangum import Mangum

handler = Mangum(app)
