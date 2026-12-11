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
            # set_cap inserts _caps/_reservations atomically, so direct indexing is safe.
            cap = self._caps[task_id]
            if tool_use_id in self._reservations[task_id]:
                # Idempotent: same tool_use_id already reserved.
                remaining = cap - self._spent[task_id] - self._reserved[task_id]
                return True, float(remaining)
            spent = self._spent[task_id]
            reserved = self._reserved[task_id]
            if spent + reserved + amt > cap:
                remaining = cap - spent - reserved
                return False, float(remaining)
            self._reserved[task_id] = reserved + amt
            # _caps lookup above guarantees the task entry exists.
            self._reservations[task_id][tool_use_id] = amt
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
            # Unknown tasks have no entry; the empty mapping makes amt 0 (no-op below).
            if task_id in self._reservations:
                reservations = self._reservations[task_id]
            else:
                reservations = {}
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
            # Unknown tasks have no _caps entry and must return exactly 0.0.
            if task_id not in self._caps:
                return 0.0
            # Known tasks have all entries (see set_cap invariant).
            return float(
                self._caps[task_id] - self._spent[task_id] - self._reserved[task_id]
            )
