"""Thread-safe cost budget guard for provider requests."""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Dict, Optional


class CostGuard:
    def __init__(self, limit_usd: float = 0.0) -> None:
        self.limit_usd = float(limit_usd or 0.0)
        self._spent = 0.0
        self._reservations: Dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def estimate_tokens(text: str) -> int:
        return max(1, len(text or "") // 4)

    def estimate_cost(
        self,
        *,
        provider: str,
        model: str,
        prompt: str,
        max_output_tokens: int,
        input_price_per_1m: float = 0.0,
        output_price_per_1m: float = 0.0,
    ) -> float:
        if provider != "bedrock":
            return 0.0
        in_tokens = self.estimate_tokens(prompt)
        out_tokens = max(1, int(max_output_tokens or 0))
        return (in_tokens * input_price_per_1m + out_tokens * output_price_per_1m) / 1_000_000.0

    def reserve(self, amount: float) -> tuple[bool, str]:
        amount = max(0.0, float(amount or 0.0))
        if self.limit_usd <= 0:
            rid = str(uuid.uuid4())
            with self._lock:
                self._reservations[rid] = amount
            return True, rid
        with self._lock:
            reserved = sum(self._reservations.values())
            if self._spent + reserved + amount > self.limit_usd:
                return False, ""
            rid = str(uuid.uuid4())
            self._reservations[rid] = amount
            return True, rid

    def reconcile(self, reservation_id: str, actual_cost: float) -> None:
        with self._lock:
            self._reservations.pop(reservation_id, None)
            self._spent += max(0.0, float(actual_cost or 0.0))

    def release(self, reservation_id: str) -> None:
        with self._lock:
            self._reservations.pop(reservation_id, None)

    def spent(self) -> float:
        with self._lock:
            return self._spent

    def reserved(self) -> float:
        with self._lock:
            return sum(self._reservations.values())
