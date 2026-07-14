"""Canonical domain entities. Field shapes are pinned by the architecture spine
(AD-3, AD-12 through AD-17) and must not diverge from it -- every downstream
module (adapters, agents, graph, MCP server) is written against these exact
shapes.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["INFO", "WARNING", "CRITICAL"]

FindingCategory = Literal[
    "UNKNOWN_ITEM",
    "STOCK_EXCEEDED",
    "DUPLICATE_INVOICE",
    "DATA_INTEGRITY",
    "MATH_MISMATCH",
    "CURRENCY_MISMATCH",
    "FRAUD_SIGNAL",
    "PRICE_DEVIATION",
]

Decision = Literal["approve", "reject", "escalate_to_human"]

# Tightness ordering for Decision, loosest to tightest (AD-7). Shared by
# QA/Critic's tighten-only enforcement (core/agents/qa_critic.py) and by
# the offline reasoning adapter's own concur-vs-tighten check -- defined
# here, in core, so the adapter can import it without QA needing to
# import anything from backend/adapters.
_DECISION_TIGHTNESS: dict[Decision, int] = {
    "approve": 0,
    "escalate_to_human": 1,
    "reject": 2,
}

Stage = Literal[
    "ingestion",
    "validation",
    "approval",
    "qa_critic",
    "payment",
    "rejected",
    "escalated",
    "paid",
]


class Amount(BaseModel):
    """Every monetary field in the system is typed Amount (AD-10, AD-12) --
    there are zero bare-numeric monetary fields anywhere in this module."""

    model_config = ConfigDict(frozen=True)

    value: Decimal
    currency: str = "USD"

    def __str__(self) -> str:
        return f"{self.value} {self.currency}"


class RawLineItem(BaseModel):
    """A line item as literally extracted, before any matching/validation."""

    raw_name: str
    quantity: Any = None
    unit_price: Any = None
    line_amount: Any = None


class RawExtraction(BaseModel):
    """Named intermediate returned by InvoiceSourcePort.parse() (AD-3).

    A raw field bag -- deliberately loose typing (Any / str) since this is
    what a deterministic parser could pull off the page before any
    validation or normalization. The Ingestion agent maps this into a
    complete Invoice, never the parser adapter itself.
    """

    invoice_number: str | None = None
    vendor: str | None = None
    date: str | None = None
    due_date: str | None = None
    currency: str = "USD"
    line_items: list[RawLineItem] = Field(default_factory=list)
    totals: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    source_path: str = ""
    source_format: str = ""


class LineItem(BaseModel):
    """AD-12."""

    raw_name: str
    matched_item: str | None = None
    quantity: int
    unit_price: Amount
    line_amount: Amount | None = None


class Invoice(BaseModel):
    """AD-12. Exactly this field list -- no others. Raw/parsed doubling per
    AD-11 is not an "additional field," it's the required representation."""

    invoice_number: str
    vendor_raw: str
    vendor_parsed: str | None = None
    amount: Amount
    due_date_raw: str
    due_date_parsed: date | None = None
    currency: str = "USD"
    line_items: list[LineItem] = Field(default_factory=list)
    raw_extraction_notes: list[str] = Field(default_factory=list)


class Finding(BaseModel):
    """AD-13. Produced only by deterministic validation tools -- Approval
    and QA reason over this list, they never generate findings themselves."""

    category: FindingCategory
    severity: Severity
    message: str
    raw_evidence: dict[str, Any] = Field(default_factory=dict)


class ApprovalDecision(BaseModel):
    """AD-17."""

    decision: Decision
    rationale: str
    round: int = 1


class CritiqueNote(BaseModel):
    """AD-16. The structured payload a revision loop carries -- never a bare
    retry signal."""

    targeted_findings: list[Finding]
    required_change: str


class CheckStockResult(BaseModel):
    in_stock: bool
    available_qty: int


class PaymentResult(BaseModel):
    paid: bool
    reason: str | None = None


class GraphState(BaseModel):
    """AD-14. The single shared LangGraph state. Only the node that owns a
    given stage writes to its corresponding fields."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    invoice: Invoice | None = None
    raw_extraction: RawExtraction | None = None
    findings: list[Finding] = Field(default_factory=list)
    approval_decision: ApprovalDecision | None = None
    critique_note: CritiqueNote | None = None
    ingestion_repair_count: int = 0
    qa_revision_count: int = 0
    stage: Stage = "ingestion"

    # AD-16: Validation's loop-back to Ingestion names the specific
    # unparseable field(s) rather than a generic retry signal.
    repair_targets: list[str] = Field(default_factory=list)

    # Not part of AD-14's core contract, but required plumbing carried
    # alongside state: the source file path driving this run.
    source_path: str = ""
