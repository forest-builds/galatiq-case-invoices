"""Payment agent (AD-4, AD-8, AD-9). Terminal node reached for all three
outcomes. record_decision is called exactly once here, after the QA loop
has terminated (AD-4's cardinality contract) -- never per draft.

escalate_to_human is a terminal state for THIS CLI invocation (AD-8): the
rationale is recorded, an escalated_snapshot audit entry captures the full
Invoice for later --resolve lookup, and the process exits with code 2. No
in-process blocking prompt, no automatic resumption.
"""

from __future__ import annotations

import logging

from backend.core.domain import GraphState
from backend.core.ports import InventoryLedgerPort, PaymentPort

logger = logging.getLogger(__name__)


def make_finalize_node(ledger: InventoryLedgerPort, payment: PaymentPort):
    def finalize(state: GraphState) -> dict:
        assert state.invoice is not None and state.approval_decision is not None
        invoice = state.invoice
        decision = state.approval_decision

        ledger.record_decision(invoice.invoice_number, decision.decision, decision.rationale, decision.round)

        if decision.decision == "approve":
            vendor_name = invoice.vendor_parsed or invoice.vendor_raw
            payment.pay(invoice.invoice_number, vendor_name, invoice.amount)
            line_items = [
                {"item_name": li.matched_item, "quantity": li.quantity}
                for li in invoice.line_items
                if li.matched_item
            ]
            result = ledger.finalize_payment(invoice.invoice_number, line_items)
            ledger.append_audit_log(
                invoice.invoice_number,
                "payment_finalized",
                f"paid={result.paid} reason={result.reason}",
            )
            logger.info("finalize: %s paid=%s", invoice.invoice_number, result.paid)
            return {"stage": "paid"}

        if decision.decision == "escalate_to_human":
            snapshot = invoice.model_dump_json()
            ledger.append_audit_log(invoice.invoice_number, "escalated_snapshot", snapshot)
            logger.info("finalize: %s escalated to human review", invoice.invoice_number)
            return {"stage": "escalated"}

        ledger.append_audit_log(invoice.invoice_number, "rejected", decision.rationale)
        logger.info("finalize: %s rejected", invoice.invoice_number)
        return {"stage": "rejected"}

    return finalize
