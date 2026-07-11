"""Typed exception hierarchy for Port failures (AD-15). Every Port method
that can fail raises one of these -- no Port method returns a sentinel
error value. Core code catches specific types at defined boundaries in
graph.py.
"""

from __future__ import annotations


class PortError(Exception):
    """Base class for all Port-boundary failures."""


class InvoiceSourceError(PortError):
    """Raised by InvoiceSourcePort adapters when a file cannot be read or
    is structurally unrecoverable (not merely messy -- see AD-11, messy
    data still produces a RawExtraction)."""


class InventoryLedgerError(PortError):
    """Base class for InventoryLedgerPort (MCP) failures."""


class AlreadyPaidError(InventoryLedgerError):
    """Raised when finalize_payment is attempted against an invoice_number
    that already has paid=1 in the ledger (AD-9 idempotency)."""


class ReasoningError(PortError):
    """Base class for ReasoningPort failures (bad LLM output, timeout,
    auth failure). Caught at the node boundary in graph.py, which falls
    back to the offline adapter's result for that step."""


class ReasoningTimeoutError(ReasoningError):
    pass


class PaymentError(PortError):
    """Raised by PaymentPort adapters on failure to execute payment."""
