"""In-memory, idempotent mock implementation of PaymentPort (AD-4/AD-9)."""

from __future__ import annotations

import threading

from backend.core.domain import Amount
from backend.core.errors import PaymentError
from backend.core.ports import PaymentPort


class MockPaymentAdapter(PaymentPort):
    def __init__(self) -> None:
        self._payments: dict[str, tuple[str, Amount, dict[str, str]]] = {}
        self._lock = threading.Lock()

    @property
    def processed_keys(self) -> set[str]:
        with self._lock:
            return set(self._payments)

    @property
    def transfer_count(self) -> int:
        with self._lock:
            return len(self._payments)

    def pay(
        self, idempotency_key: str, vendor: str, amount: Amount
    ) -> dict[str, str]:
        with self._lock:
            previous = self._payments.get(idempotency_key)
            if previous is not None:
                previous_vendor, previous_amount, previous_result = previous
                if previous_vendor != vendor or previous_amount != amount:
                    raise PaymentError(
                        "Payment idempotency key reused with different details: "
                        f"{idempotency_key!r}"
                    )
                return previous_result.copy()

            result = {"status": "success", "idempotency_key": idempotency_key}
            self._payments[idempotency_key] = (vendor, amount, result)
            print(f"Paid {amount} to {vendor}")
            return result.copy()
