"""Settings and session stores for the buyer chat front door (Plan 24 §2.2).

Protocols plus the in-memory implementation and the DynamoDB-backed
``DynamoSettingsStore`` (Plan 62 §6.1/§6.2, over the RETAIN
``user-settings`` table keyed by ``user_id`` = token ``sub``). These
seams are the only surface ``main`` depends on. Defaults are the D5
unset-settings values: no postal code, no shipping method, empty
profile, and a 0.05 USDC per-turn spending allowance for accounts with
no saved settings (an explicitly stored 0.0 disables paid tools).
"""

import copy
import threading
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol
from uuid import uuid4

from .traces import _from_dynamo_numbers, _to_dynamo_numbers


@dataclass
class AccountSettings:
    """Per-account settings keyed by the token ``sub`` in the store."""

    postal_code: str | None = None
    shipping_method: str | None = None
    customer_profile: dict = field(default_factory=dict)
    # D7 (human gate): a JSON-number float, deviating from the §6
    # Decimal-string recommendation. The ledger consumes it as float.
    per_turn_spending_usdc: float = 0.05


class SettingsStore(Protocol):
    """Per-account settings persistence seam."""

    def get(self, sub: str) -> AccountSettings | None: ...

    def save(self, sub: str, settings: AccountSettings) -> AccountSettings: ...


class InMemorySettingsStore:
    """Dict + lock settings store keyed by token ``sub``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_sub: dict[str, AccountSettings] = {}

    def get(self, sub: str) -> AccountSettings | None:
        with self._lock:
            return self._by_sub.get(sub)

    def save(self, sub: str, settings: AccountSettings) -> AccountSettings:
        with self._lock:
            self._by_sub[sub] = settings
            return settings


def _profile_from_item(item: dict) -> dict:
    """Stored ``customer_profile`` as plain values ({} when absent/null)."""
    profile = item.get("customer_profile")
    if not isinstance(profile, dict):
        return {}
    converted = _from_dynamo_numbers(profile)
    return converted if isinstance(converted, dict) else {}


def _cap_from_item(item: dict) -> float:
    """Stored cap as float; the 0.05 default when the field is absent."""
    if "per_turn_spending_usdc" not in item:
        return AccountSettings().per_turn_spending_usdc
    return float(item["per_turn_spending_usdc"])


def _settings_from_item(item: dict) -> AccountSettings:
    """Settings for one stored item; defaults fill absent fields.

    Explicit ``null`` postal/shipping values are preserved (``get``
    yields ``None`` for both absent and explicit-null, which is exactly
    the unset semantics), and a stored ``0.0`` cap stays ``0.0``.
    """
    return AccountSettings(
        postal_code=item.get("postal_code"),
        shipping_method=item.get("shipping_method"),
        customer_profile=_profile_from_item(item),
        per_turn_spending_usdc=_cap_from_item(item),
    )


class DynamoSettingsStore:
    """``user-settings`` table store keyed by ``user_id`` = token ``sub``.

    Structural table seam (``get_item``/``put_item`` only; no boto3
    import at module level): ``get`` is a consistent read returning
    ``None`` for a missing item and D5 defaults for absent fields of a
    partial item; ``save`` is a full-replace ``put_item`` whose item
    fields are ``user_id``, ``postal_code``, ``shipping_method``,
    ``customer_profile`` (deep-copied, numbers as ``Decimal``), and
    ``per_turn_spending_usdc`` as ``Decimal(str(float))``.
    """

    def __init__(self, table: object) -> None:
        self._table = table

    def get(self, sub: str) -> AccountSettings | None:
        response = self._table.get_item(Key={"user_id": sub}, ConsistentRead=True)
        item = response.get("Item") if isinstance(response, dict) else None
        if item is None:
            return None
        return _settings_from_item(item)

    def save(self, sub: str, settings: AccountSettings) -> AccountSettings:
        item = {
            "user_id": sub,
            "postal_code": settings.postal_code,
            "shipping_method": settings.shipping_method,
            "customer_profile": _to_dynamo_numbers(
                copy.deepcopy(settings.customer_profile)
            ),
            "per_turn_spending_usdc": Decimal(
                str(float(settings.per_turn_spending_usdc))
            ),
        }
        self._table.put_item(Item=item)
        return settings


@dataclass
class SessionRecord:
    """One chat session: identity, agent state, history, and its lock.

    ``agent_state`` is the session record's own dict object; the turn
    runner mutates it in place (via ``commit_order``/``clear_product_lock``
    in production) and those mutations persist across turns because the
    object identity is stable for the life of the session.
    """

    owner_sub: str
    session_id: str = field(default_factory=lambda: str(uuid4()))
    agent_state: dict = field(
        default_factory=lambda: {
            "product_id": None,
            "locked_store": None,
            "coupon_code": None,
        }
    )
    history: list[dict] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)


class SessionStore(Protocol):
    """Chat session persistence seam."""

    def create(self, owner_sub: str) -> SessionRecord: ...

    def get(self, session_id: str) -> SessionRecord | None: ...


class InMemorySessionStore:
    """Dict + lock session store keyed by ``session_id``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_id: dict[str, SessionRecord] = {}

    def create(self, owner_sub: str) -> SessionRecord:
        record = SessionRecord(owner_sub=owner_sub)
        with self._lock:
            self._by_id[record.session_id] = record
        return record

    def get(self, session_id: str) -> SessionRecord | None:
        with self._lock:
            return self._by_id.get(session_id)
