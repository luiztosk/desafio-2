"""Settings and session stores for the buyer chat front door (Plan 24 §2.2).

Protocols plus process-local in-memory implementations. Persistence
(DynamoDB) is a later phase; these seams are the only surface ``main``
depends on. Defaults are the D5 unset-settings values: no postal code, no
shipping method, empty profile, and a 0.05 USDC per-turn spending
allowance for accounts with no saved settings (an explicitly stored
0.0 disables paid tools).
"""

import threading
from dataclasses import dataclass, field
from typing import Protocol
from uuid import uuid4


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
