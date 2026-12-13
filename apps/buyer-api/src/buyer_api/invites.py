"""Admin-invite seam for ``POST /admin/invites`` (Plan 55 §D5.1).

The ``CognitoAdmin`` protocol is the fakeable boundary between the
buyer app and Cognito user administration: production wiring lands in
the runtime composition root with a lazy boto3 client, while tests
inject a recording double. Importing this module never imports boto3.
Audit lines carry only the inviter ``sub``, the action, the outcome,
and a SHA-256 fingerprint prefix of the target email — never the raw
email and never any token material.
"""

import hashlib
import logging
from typing import Literal, Protocol

ADMIN_GROUP = "Admins"

logger = logging.getLogger("buyer_api.invites")


class InviteInvalidParameter(Exception):
    """The Cognito backend rejected an invite parameter as invalid.

    The endpoint maps this typed signal to a generic 422; raw backend
    error text (which may carry submitted values) never reaches the
    response or the log line.
    """


class CognitoAdmin(Protocol):
    """User-administration operations the invite endpoint needs."""

    def create_user(self, email: str) -> Literal["created", "exists"]:
        """Create the user (invite emailed); report prior existence."""
        ...

    def reset_password(self, email: str) -> None:
        """Email a fresh temporary password (invite resend path)."""
        ...

    def add_to_group(self, email: str, group: str) -> None:
        """Place the user in ``group`` (idempotent assertion)."""
        ...


def is_valid_invite_email(email: str) -> bool:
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
    return all(domain.split("."))


def email_fingerprint(email: str) -> str:
    """Correlatable target fingerprint: ``sha256(email)[:12]`` hex."""
    return hashlib.sha256(email.encode()).hexdigest()[:12]


def log_invite_attempt(sub: str, action: str, outcome: str, email: str) -> None:
    """Emit one structured audit line (fingerprint only, never raw PII)."""
    logger.info(
        "invite sub=%s action=%s outcome=%s fingerprint=%s",
        sub,
        action,
        outcome,
        email_fingerprint(email),
    )
