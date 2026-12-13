"""Admin-invite endpoint + token_use pin tests (Plan 55 §D2/§D5.1).

Fake ``verify_fn`` token map (test_chat.py pattern) + recording fake
``CognitoAdmin`` seam. No AWS, network, or LLM is contacted. Covers
ACC-072..075 backend legs, generic 401/403/422/500 mapping, audit-log
fingerprint hygiene, and the ``token_use == "id"`` pin on every route
sharing the authorizer dependency.
"""

import hashlib
import logging
from typing import Any

import pytest
from fastapi.testclient import TestClient

from buyer_api.invites import InviteInvalidParameter
from buyer_api.main import create_app
from buyer_api.turn_runner import TurnOutcome

TOKENS = {
    "admin-token": {
        "sub": "admin-sub",
        "token_use": "id",
        "cognito:groups": ["Admins"],
    },
    "user-token": {"sub": "user-sub", "token_use": "id"},
    "access-token": {"sub": "user-sub", "token_use": "access"},
    "no-use-token": {"sub": "user-sub"},
    "other-use-token": {"sub": "user-sub", "token_use": "refresh"},
    "group-string-token": {
        "sub": "user-sub",
        "token_use": "id",
        "cognito:groups": "Admins",
    },
}
ADMIN_AUTH = {"Authorization": "Bearer admin-token"}
USER_AUTH = {"Authorization": "Bearer user-token"}
TARGET_EMAIL = "invitee@example.com"


def fake_verify(token: str) -> dict[str, Any]:
    if token not in TOKENS:
        raise ValueError("invalid token")
    return dict(TOKENS[token])


class FakeCognitoAdmin:
    """Recording seam double: scripts create result / faults per test."""

    def __init__(
        self,
        create_result: str = "created",
        create_error: Exception | None = None,
        reset_error: Exception | None = None,
    ) -> None:
        self.create_result = create_result
        self.create_error = create_error
        self.reset_error = reset_error
        self.calls: list[tuple] = []

    def create_user(self, email: str) -> str:
        self.calls.append(("create_user", email))
        if self.create_error is not None:
            raise self.create_error
        return self.create_result

    def reset_password(self, email: str) -> None:
        self.calls.append(("reset_password", email))
        if self.reset_error is not None:
            raise self.reset_error

    def add_to_group(self, email: str, group: str) -> None:
        self.calls.append(("add_to_group", email, group))


class SpyRunner:
    def __init__(self) -> None:
        self.requests: list = []

    def run(self, request: Any) -> TurnOutcome:
        self.requests.append(request)
        return TurnOutcome(text="ok")


def build_client(seam: Any = ..., runner: SpyRunner | None = None):
    runner = runner if runner is not None else SpyRunner()
    seam = FakeCognitoAdmin() if seam is ... else seam
    app = create_app(
        verify_fn=fake_verify, turn_runner=runner, cognito_admin=seam
    )
    return TestClient(app, raise_server_exceptions=False), seam, runner


def fingerprint(email: str) -> str:
    return hashlib.sha256(email.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# ACC-072: unauthenticated -> 401, no Cognito call
# ---------------------------------------------------------------------------
def test_invites_no_token_401_no_seam_call():
    client, seam, _ = build_client()
    response = client.post("/admin/invites", json={"email": TARGET_EMAIL})
    assert response.status_code == 401
    assert seam.calls == []


def test_invites_invalid_token_401_no_seam_call():
    client, seam, _ = build_client()
    response = client.post(
        "/admin/invites",
        json={"email": TARGET_EMAIL},
        headers={"Authorization": "Bearer nope"},
    )
    assert response.status_code == 401
    assert seam.calls == []


# ---------------------------------------------------------------------------
# ACC-073: non-admin -> 403, groups only from claims, no user created
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "headers,payload",
    [
        (USER_AUTH, {"email": TARGET_EMAIL}),
        (USER_AUTH, {"email": TARGET_EMAIL, "admin": True}),
        (
            {"Authorization": "Bearer group-string-token"},
            {"email": TARGET_EMAIL, "admin": True},
        ),
    ],
)
def test_invites_non_admin_403_no_seam_call(headers, payload):
    client, seam, _ = build_client()
    response = client.post("/admin/invites", json=payload, headers=headers)
    assert response.status_code == 403
    assert response.json() == {"detail": "Forbidden"}
    assert seam.calls == []


# ---------------------------------------------------------------------------
# ACC-074: admin invites new email -> 201 invited (+ group iff admin)
# ---------------------------------------------------------------------------
def test_invites_admin_create_201_no_group_by_default():
    client, seam, _ = build_client()
    response = client.post(
        "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
    )
    assert response.status_code == 201
    assert response.json() == {
        "status": "invited",
        "email": TARGET_EMAIL,
        "admin": False,
    }
    assert seam.calls == [("create_user", TARGET_EMAIL)]


def test_invites_admin_create_201_with_group_when_admin_true():
    client, seam, _ = build_client()
    response = client.post(
        "/admin/invites",
        json={"email": TARGET_EMAIL, "admin": True},
        headers=ADMIN_AUTH,
    )
    assert response.status_code == 201
    assert response.json()["admin"] is True
    assert seam.calls == [
        ("create_user", TARGET_EMAIL),
        ("add_to_group", TARGET_EMAIL, "Admins"),
    ]


# ---------------------------------------------------------------------------
# ACC-075: existing user -> 200 invite_resent (reset; group iff admin)
# ---------------------------------------------------------------------------
def test_invites_existing_resend_200_no_group_by_default():
    client, seam, _ = build_client(seam=FakeCognitoAdmin(create_result="exists"))
    response = client.post(
        "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
    )
    assert response.status_code == 200
    assert response.json() == {
        "status": "invite_resent",
        "email": TARGET_EMAIL,
        "admin": False,
    }
    assert seam.calls == [
        ("create_user", TARGET_EMAIL),
        ("reset_password", TARGET_EMAIL),
    ]


def test_invites_existing_resend_200_group_when_admin_true():
    client, seam, _ = build_client(seam=FakeCognitoAdmin(create_result="exists"))
    response = client.post(
        "/admin/invites",
        json={"email": TARGET_EMAIL, "admin": True},
        headers=ADMIN_AUTH,
    )
    assert response.status_code == 200
    assert seam.calls == [
        ("create_user", TARGET_EMAIL),
        ("reset_password", TARGET_EMAIL),
        ("add_to_group", TARGET_EMAIL, "Admins"),
    ]


# ---------------------------------------------------------------------------
# 422: malformed email / strict body / seam InvalidParameter
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "email",
    [
        "no-at.example.com",
        "two@@example.com",
        "@example.com",
        "local@",
        "local@nodot",
        "local@.example.com",
        "local@example.com.",
        "local@example..com",
        "has space@example.com",
        "",
    ],
)
def test_invites_bad_email_422_generic_no_seam_call(email):
    client, seam, _ = build_client()
    response = client.post(
        "/admin/invites", json={"email": email}, headers=ADMIN_AUTH
    )
    assert response.status_code == 422
    assert seam.calls == []


@pytest.mark.parametrize(
    "payload",
    [
        {"email": 123},
        {"email": TARGET_EMAIL, "admin": "yes"},
        {"email": TARGET_EMAIL, "admin": 1},
        {"email": TARGET_EMAIL, "groups": ["Admins"]},
        {"admin": True},
        {},
    ],
)
def test_invites_strict_body_422_no_seam_call(payload):
    client, seam, _ = build_client()
    response = client.post("/admin/invites", json=payload, headers=ADMIN_AUTH)
    assert response.status_code == 422
    assert seam.calls == []


def test_invites_seam_invalid_parameter_422_generic_no_leak():
    seam = FakeCognitoAdmin(
        create_error=InviteInvalidParameter("backend detail: " + TARGET_EMAIL)
    )
    client, _, _ = build_client(seam=seam)
    response = client.post(
        "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid email"}
    assert TARGET_EMAIL not in response.text


# ---------------------------------------------------------------------------
# 500: seam None / generic seam fault / unknown create result - generic only
# ---------------------------------------------------------------------------
def test_invites_seam_none_500_generic():
    client, seam, _ = build_client(seam=None)
    assert seam is None
    response = client.post(
        "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Invite service unavailable"}


def test_invites_seam_generic_fault_500_no_leak():
    seam = FakeCognitoAdmin(create_error=RuntimeError("boom " + TARGET_EMAIL))
    client, _, _ = build_client(seam=seam)
    response = client.post(
        "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Invite service unavailable"}
    assert "boom" not in response.text


def test_invites_seam_reset_fault_500_generic():
    seam = FakeCognitoAdmin(
        create_result="exists", reset_error=RuntimeError("reset boom")
    )
    client, _, _ = build_client(seam=seam)
    response = client.post(
        "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
    )
    assert response.status_code == 500
    assert seam.calls == [
        ("create_user", TARGET_EMAIL),
        ("reset_password", TARGET_EMAIL),
    ]


def test_invites_unknown_create_result_500_generic():
    client, seam, _ = build_client(seam=FakeCognitoAdmin(create_result="weird"))
    response = client.post(
        "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
    )
    assert response.status_code == 500
    assert seam.calls == [("create_user", TARGET_EMAIL)]


# ---------------------------------------------------------------------------
# Audit log: fingerprint present, raw email and token material absent
# ---------------------------------------------------------------------------
def test_audit_log_fingerprint_only_on_create(caplog):
    client, _, _ = build_client()
    with caplog.at_level(logging.INFO, logger="buyer_api.invites"):
        client.post(
            "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
        )
    assert fingerprint(TARGET_EMAIL) in caplog.text
    assert "invites.create" in caplog.text
    assert TARGET_EMAIL not in caplog.text
    assert "admin-token" not in caplog.text


def test_audit_log_fingerprint_only_on_resend_and_forbidden(caplog):
    client, _, _ = build_client(seam=FakeCognitoAdmin(create_result="exists"))
    with caplog.at_level(logging.INFO, logger="buyer_api.invites"):
        client.post(
            "/admin/invites", json={"email": TARGET_EMAIL}, headers=ADMIN_AUTH
        )
        client.post(
            "/admin/invites", json={"email": TARGET_EMAIL}, headers=USER_AUTH
        )
    assert caplog.text.count(fingerprint(TARGET_EMAIL)) == 2
    assert "invites.resend" in caplog.text
    assert "forbidden" in caplog.text
    assert TARGET_EMAIL not in caplog.text
    assert "admin-token" not in caplog.text
    assert "user-token" not in caplog.text


# ---------------------------------------------------------------------------
# Plan 55 §D2: token_use != "id" -> 401 no side effects on every route
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "route,method,headers,body",
    [
        ("/chat", "post", "access", {"message": "hi"}),
        ("/chat", "post", "no-use", {"message": "hi"}),
        ("/chat", "post", "other-use", {"message": "hi"}),
        ("/settings", "put", "access", {"postal_code": "01310-000"}),
        ("/settings", "put", "no-use", {"postal_code": "01310-000"}),
        ("/settings", "put", "other-use", {"postal_code": "01310-000"}),
        ("/admin/invites", "post", "access", {"email": TARGET_EMAIL}),
        ("/admin/invites", "post", "no-use", {"email": TARGET_EMAIL}),
        ("/admin/invites", "post", "other-use", {"email": TARGET_EMAIL}),
    ],
)
def test_token_use_not_id_401_no_side_effects(route, method, headers, body):
    client, seam, runner = build_client()
    response = getattr(client, method)(
        route, json=body, headers={"Authorization": f"Bearer {headers}-token"}
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid token"}
    assert runner.requests == []
    assert seam.calls == []
