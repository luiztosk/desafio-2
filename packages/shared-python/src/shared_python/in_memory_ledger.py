"""In-memory ledger implementing the shared `Ledger` protocol.

Used by benchmarks so runs are self-contained and reproducible without AWS.
Thread-safe via `threading.Lock`. Idempotent on `tool_use_id`.
"""

import threading
from decimal import Decimal
from typing import Dict, Tuple

from shared_python.ledger import Ledger


class InMemoryLedger(Ledger):
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._caps: Dict[str, Decimal] = {}
        self._spent: Dict[str, Decimal] = {}
        self._reserved: Dict[str, Decimal] = {}
        self._reservations: Dict[str, Dict[str, Decimal]] = {}

    def set_cap(self, task_id: str, cap_usdc: float) -> None:
        with self._lock:
            self._caps[task_id] = Decimal(str(cap_usdc))
            self._spent.setdefault(task_id, Decimal("0"))
            self._reserved.setdefault(task_id, Decimal("0"))
            self._reservations.setdefault(task_id, {})

    def reserve(
        self, task_id: str, tool_use_id: str, amount: float
    ) -> Tuple[bool, float]:
        amt = Decimal(str(amount))
        with self._lock:
            cap = self._caps.get(task_id, Decimal("0"))
            if tool_use_id in self._reservations.get(task_id, {}):
                # Idempotent: same tool_use_id already reserved.
                remaining = cap - self._spent[task_id] - self._reserved[task_id]
                return True, float(remaining)
            spent = self._spent[task_id]
            reserved = self._reserved[task_id]
            if spent + reserved + amt > cap:
                remaining = cap - spent - reserved
                return False, float(remaining)
            self._reserved[task_id] = reserved + amt
            self._reservations.setdefault(task_id, {})[tool_use_id] = amt
            remaining = cap - spent - self._reserved[task_id]
            return True, float(remaining)

    def settle(
        self,
        task_id: str,
        tool_use_id: str,
        success: bool,
        was_cancelled: bool,
    ) -> None:
        with self._lock:
            reservations = self._reservations.get(task_id, {})
            amt = reservations.pop(tool_use_id, Decimal("0"))
            if amt == 0:
                return
            if success:
                self._spent[task_id] = self._spent[task_id] + amt
                self._reserved[task_id] = self._reserved[task_id] - amt
            else:
                # Failure or cancellation: release the reservation, do not charge.
                self._reserved[task_id] = self._reserved[task_id] - amt

    def remaining(self, task_id: str) -> float:
        with self._lock:
            cap = self._caps.get(task_id, Decimal("0"))
            spent = self._spent.get(task_id, Decimal("0"))
            reserved = self._reserved.get(task_id, Decimal("0"))
            return float(cap - spent - reserved)
