# PRODUCTION entrypoint (Plan 45 D2; Plan 52 D3/D4): real app via
# seller_api.main. Loader (Lambda secrets) runs before the app
# import; Mangum backs the handler. Env plumbing only.
import json
import os


def _fetch(arn_env: str, target: str) -> str:
    import boto3

    try:
        value = boto3.client("secretsmanager").get_secret_value(
            SecretId=os.environ[arn_env]).get("SecretString")
    except Exception as exc:
        raise RuntimeError(f"fetch {target} from {arn_env} failed") from exc
    if not value:
        raise RuntimeError(f"no SecretString for {target} from {arn_env}")
    return value


def _load_secrets() -> None:
    if not os.environ.get("SELLER_ADDRESS"):
        if not os.environ.get("SELLER_ADDRESS_SECRET_ARN"):
            raise RuntimeError(
                "SELLER_ADDRESS unset and SELLER_ADDRESS_SECRET_ARN unset")
        os.environ["SELLER_ADDRESS"] = _fetch(
            "SELLER_ADDRESS_SECRET_ARN", "SELLER_ADDRESS")
    if os.environ.get("CDP_API_KEY_ID") and os.environ.get(
            "CDP_API_KEY_SECRET"):
        return
    if not os.environ.get("CDP_CREDENTIALS_SECRET_ARN"):
        return
    try:
        parsed = json.loads(_fetch(
            "CDP_CREDENTIALS_SECRET_ARN", "CDP_API_KEY_ID"))
    except ValueError as exc:
        raise RuntimeError(
            "CDP_CREDENTIALS_SECRET_ARN is not valid JSON") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("CDP_CREDENTIALS_SECRET_ARN is not an object")
    for field in ("CDP_API_KEY_ID", "CDP_API_KEY_SECRET"):
        if field not in parsed:
            raise RuntimeError(
                f"{field} missing in CDP_CREDENTIALS_SECRET_ARN")
        os.environ[field] = str(parsed[field])


_load_secrets()
from seller_api.main import app  # (uvicorn app:app)
from mangum import Mangum

handler = Mangum(app)
