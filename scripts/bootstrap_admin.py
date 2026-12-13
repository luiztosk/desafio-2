#!/usr/bin/env python3
"""Bootstrap the first root admin in the Cognito pool (Plan 55 §D4).

Operator-run only. The root email is read from ``FIRST_ADMIN_EMAIL``
in the shell environment (name only in this repo; the value never
appears in code, templates, or logs here). Pool id resolves from
``--user-pool-id``, then ``COGNITO_USER_POOL_ID``, then
``cdk-outputs.json``; anything missing fails closed with a named
error and no mutating call. The ``Admins`` group is owned by CDK —
this script only uses it and refuses to run until slice-A infra is
deployed. Cognito generates the temporary password and emails the
invitation: no ``Password=`` is ever passed, and no credentials are
printed. Module import never imports boto3 (lazy factory seam).
"""

import argparse
import json
import os
import sys
from pathlib import Path

ADMIN_GROUP = "Admins"
DEFAULT_OUTPUTS_PATHS = (Path("cdk-outputs.json"), Path("infra/cdk-outputs.json"))


class BootstrapError(Exception):
    """Fail-closed operator error with a named, actionable message."""


def build_client(region=None):
    """Lazy boto3 client factory (the only boto3 import in this module)."""
    import boto3  # lazy: keeps module import boto3-free for tests

    return boto3.client("cognito-idp", region_name=region)


def is_valid_email(email: str) -> bool:
    """Single ``@``, non-empty local/domain, dotted non-empty labels."""
    if email.count("@") != 1:
        return False
    local, domain = email.split("@")
    if not local or not domain:
        return False
    if any(character.isspace() for character in email):
        return False
    if "." not in domain:
        return False
    if domain.startswith(".") or domain.endswith("."):
        return False
    return all(domain.split("."))


def _error_code(exc: Exception) -> str:
    """Best-effort Cognito ``Error.Code`` from a boto3-style exception."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return ""
    error = response.get("Error")
    if not isinstance(error, dict):
        return ""
    return str(error.get("Code") or "")


def resolve_email(environ) -> str:
    email = (environ.get("FIRST_ADMIN_EMAIL") or "").strip()
    if not email:
        raise BootstrapError(
            "FIRST_ADMIN_EMAIL is unset or empty; export it in the "
            "operator shell and rerun (never guessed)"
        )
    if not is_valid_email(email):
        raise BootstrapError(
            "FIRST_ADMIN_EMAIL is not a valid email address; fix the "
            "operator shell value and rerun"
        )
    return email


def _pool_id_from_outputs(outputs_paths) -> str:
    for path in outputs_paths:
        candidate = Path(path)
        if not candidate.exists():
            continue
        try:
            data = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        nested = data.get("CognitoStack") if isinstance(data, dict) else None
        value = nested.get("UserPoolId") if isinstance(nested, dict) else None
        if not value and isinstance(data, dict):
            value = data.get("UserPoolId")
        if value:
            return str(value)
    return ""


def resolve_pool_id(cli_value, environ, outputs_paths) -> str:
    pool_id = cli_value or (environ.get("COGNITO_USER_POOL_ID") or "").strip()
    if pool_id:
        return pool_id
    pool_id = _pool_id_from_outputs(outputs_paths)
    if pool_id:
        return pool_id
    raise BootstrapError(
        "Cognito user pool id unresolved: pass --user-pool-id, set "
        "COGNITO_USER_POOL_ID, or deploy and keep cdk-outputs.json "
        "(CognitoStack UserPoolId output); never guessed"
    )


def group_exists(client, pool_id: str) -> bool:
    token = None
    while True:
        kwargs = {"UserPoolId": pool_id}
        if token:
            kwargs["NextToken"] = token
        response = client.admin_list_groups(**kwargs)
        for group in response.get("Groups", []):
            if group.get("GroupName") == ADMIN_GROUP:
                return True
        token = response.get("NextToken")
        if not token:
            return False


def user_exists(client, pool_id: str, email: str) -> bool:
    try:
        client.admin_get_user(UserPoolId=pool_id, Username=email)
    except Exception as exc:
        if _error_code(exc) == "UserNotFoundException":
            return False
        raise BootstrapError(
            "admin_get_user failed with code "
            f"{_error_code(exc) or type(exc).__name__}; resolve before rerun"
        ) from exc
    return True


def _create_user_kwargs(pool_id: str, email: str) -> dict:
    return {
        "UserPoolId": pool_id,
        "Username": email,
        "UserAttributes": [
            {"Name": "email", "Value": email},
            {"Name": "email_verified", "Value": "true"},
        ],
        "DesiredDeliveryMediums": ["EMAIL"],
    }


def run_bootstrap(client, pool_id: str, email: str, *, dry_run: bool, out) -> int:
    """Execute the bootstrap against an injected Cognito client."""
    if not group_exists(client, pool_id):
        raise BootstrapError(
            "Admins group not found in the pool; deploy slice A infra "
            "first (CDK owns the group; this script never creates it)"
        )
    if dry_run:
        if user_exists(client, pool_id, email):
            out(
                f"dry-run: user {email} exists; would assert {ADMIN_GROUP} "
                "group membership and reset the password (invite resent)"
            )
        else:
            out(
                f"dry-run: would create user {email} with an emailed "
                f"invitation and add them to the {ADMIN_GROUP} group"
            )
        return 0
    try:
        client.admin_create_user(**_create_user_kwargs(pool_id, email))
    except Exception as exc:
        if _error_code(exc) != "UsernameExistsException":
            raise BootstrapError(
                "admin_create_user failed with code "
                f"{_error_code(exc) or type(exc).__name__}; resolve before rerun"
            ) from exc
        # Idempotent rerun / pool-reset path (Plan 55 §D4 step 5).
        client.admin_get_user(UserPoolId=pool_id, Username=email)
        client.admin_add_user_to_group(
            UserPoolId=pool_id, Username=email, GroupName=ADMIN_GROUP
        )
        client.admin_reset_user_password(UserPoolId=pool_id, Username=email)
        out(
            f"existing user {email}: {ADMIN_GROUP} group asserted and "
            "invite resent (fresh temporary password emailed)"
        )
        return 0
    client.admin_add_user_to_group(
        UserPoolId=pool_id, Username=email, GroupName=ADMIN_GROUP
    )
    out(f"created user {email} (invitation emailed) and added to {ADMIN_GROUP}")
    return 0


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Bootstrap the first root admin (Plan 55 §D4)."
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--user-pool-id", default=None)
    return parser.parse_args(argv)


def main(
    argv=None,
    *,
    client_factory=build_client,
    environ=None,
    outputs_paths=DEFAULT_OUTPUTS_PATHS,
    out=print,
) -> int:
    """CLI entry; returns 0 on success, 1 on any fail-closed error."""
    env = os.environ if environ is None else environ
    args = _parse_args(argv)
    try:
        email = resolve_email(env)
        pool_id = resolve_pool_id(args.user_pool_id, env, outputs_paths)
        client = client_factory(env.get("AWS_REGION") or None)
        return run_bootstrap(
            client, pool_id, email, dry_run=args.dry_run, out=out
        )
    except BootstrapError as exc:
        print(f"bootstrap_admin: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
