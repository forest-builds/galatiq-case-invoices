"""Port protocols (AD-3, AD-4, AD-15). The core depends only on these
interfaces -- adapters implement them, the core never imports an adapter.

Every method that can fail raises a typed exception from core.errors
(AD-15) -- no sentinel return values anywhere in this file.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Literal

from pydantic import BaseModel

from backend.core.domain import (
    Amount,
    ApprovalDecision,
    CheckStockResult,
    CritiqueNote,
    Decision,
    Finding,
    Invoice,
    PaymentResult,
    RawExtraction,
)


class InvoiceSourcePort(ABC):
    """AD-3. Parser adapters never construct Invoice directly -- they
    return a RawExtraction; the Ingestion agent maps it into a complete
    Invoice plus raw_extraction_notes."""

    @abstractmethod
    def parse(self, path: str) -> RawExtraction:
        """Raises core.errors.InvoiceSourceError if the file cannot be
        read at all (not merely messy -- messy data still parses)."""


class InventoryLedgerPort(ABC):
    """AD-4. The only interface through which any code touches the
    database. Implemented by adapters/mcp_db, backed by the custom local
    MCP tool server in mcp_server/."""

    @abstractmethod
    def check_stock(self, item_name: str, quantity: int) -> CheckStockResult:
        """Single-item; Validation loops over line items."""

    @abstractmethod
    def is_duplicate_invoice(self, invoice_number: str) -> bool:
        """True if a ledger row already exists for this invoice_number."""

    @abstractmethod
    def record_decision(
        self,
        invoice_number: str,
        decision: Decision,
        rationale: str,
        round: int,
    ) -> None:
        """Called exactly once, after the QA loop terminates (not per
        draft)."""

    @abstractmethod
    def finalize_payment(
        self, invoice_number: str, line_items: list[dict]
    ) -> PaymentResult:
        """Single atomic server-side operation: checks not-already-paid,
        marks paid, decrements stock for every line item in one
        transaction (AD-9). Never raises AlreadyPaidError -- returns
        PaymentResult(paid=False, reason="already_paid") instead, since
        double-payment attempts are an expected, handled case, not an
        exceptional one."""

    @abstractmethod
    def append_audit_log(self, invoice_number: str, event: str, detail: str) -> None:
        pass

    @abstractmethod
    def get_invoice_record(self, invoice_number: str) -> dict | None:
        """Deviation from the spine's literal 5-tool list (AD-4): a 6th,
        read-only tool needed to support `main.py --resolve`, which must
        look up an escalated invoice's ledger row + audit snapshot without
        re-running the pipeline. Documented explicitly rather than silently
        added -- see the implementation report."""

    @abstractmethod
    def list_pending_escalations(self) -> list[dict]:
        """Further deviation from AD-4's pinned tool list (a 7th, read-only
        tool, following the same precedent as get_invoice_record): every
        invoice_ledger row still sitting at decision='escalate_to_human'
        with paid=0, oldest first. Backs `main.py --inbox`, which lists
        invoices awaiting a human `--resolve` call without requiring the
        operator to already know the invoice number."""

    @abstractmethod
    def get_escalation_history(self) -> list[dict]:
        """Further deviation from AD-4's pinned tool list (an 8th, read-only
        tool, following the same precedent as get_invoice_record): one row
        per invoice that has ever been escalated (a 'escalated_snapshot'
        audit_log entry exists for it), carrying the ledger's current state
        plus -- if the invoice has since been resolved via
        `main.py --resolve` -- the pre-resolution decision/rationale/round
        captured just before `record_decision` overwrote it (event
        'pre_resolution_state'), so the original escalation cause survives
        resolution. Backs `main.py --escalation-report`; see
        core/analysis.py for the pure aggregation built on top of this
        data. This is purely descriptive -- it never feeds back into
        Approval/QA decisioning."""


class QAVerdict(BaseModel):
    """Not a spine-pinned entity -- an internal detail of how the QA agent
    communicates its tighten-only verdict (AD-7) back to the graph."""

    action: Literal["concur", "tighten", "revise"]
    decision: Decision | None = None
    critique_note: CritiqueNote | None = None


class ReasoningPort(ABC):
    """AD-5. LLM or rules-based reasoning -- online (Grok via
    langchain-xai) or offline (deterministic rules), selected by
    XAI_API_KEY presence. Never used for arithmetic or fact-finding."""

    @abstractmethod
    def draft_approval(
        self,
        invoice: Invoice,
        findings: list[Finding],
        round: int,
        critique_note: CritiqueNote | None,
    ) -> ApprovalDecision:
        """Raises core.errors.ReasoningError on failure (auth, network,
        timeout, bad output) -- graph.py catches this and falls back to
        the offline adapter's result for that step, audit-logging the
        fallback."""

    @abstractmethod
    def critique(
        self, invoice: Invoice, findings: list[Finding], draft: ApprovalDecision
    ) -> QAVerdict:
        """QA's adversarial review of Approval's draft. Tighten-only
        (AD-7): may concur, tighten (approve->escalate or
        escalate->reject), or bounce back to Approval with a
        CritiqueNote for revision. Never loosens a decision."""

    @abstractmethod
    def verify_field(self, field_name: str, raw_value: str, context: dict) -> str | None:
        """AD-3's 'agent verification' step -- called only on an Ingestion
        repair round (never on the first, deterministic-only pass), for
        exactly the field(s) Validation flagged as structurally
        unparseable. Attempts to resolve raw_value to a clean value.
        Returns None if genuinely unresolvable -- never fabricates a
        plausible-looking but unfounded answer. Raises
        core.errors.ReasoningError on failure (caught by Ingestion, which
        falls back to leaving the field unresolved)."""


class PaymentPort(ABC):
    """AD-4/AD-9. Idempotent payment execution boundary."""

    @abstractmethod
    def pay(
        self, idempotency_key: str, vendor: str, amount: Amount
    ) -> dict[str, str]:
        """Execute a payment at most once for ``idempotency_key``.

        Retries with the same key and payment details return the original
        result. Reusing a key with different details raises PaymentError.
        Production adapters must enforce this guarantee at the payment
        provider boundary; the invoice number is the pipeline's stable key.
        """
