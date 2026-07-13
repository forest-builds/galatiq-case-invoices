"""Deterministic, zero-LLM implementation of ReasoningPort (AD-5, AD-7).

Applies the invoice decision policy as pure Python rules. Used whenever
XAI_API_KEY is not configured (see adapters/reasoning/__init__.py), and
also as the fallback target when the online Grok adapter raises
core.errors.ReasoningError at the graph.py node boundary.

Decision policy (mirrored, prompted rather than coded, in
adapters/reasoning/grok.py -- both adapters must reach the same
conclusion for a given (invoice, findings) pair since findings are
deterministic facts and this policy encodes a business rule, not a
judgment call):

1. Any finding with category FRAUD_SIGNAL, CURRENCY_MISMATCH, or
   DUPLICATE_INVOICE present -> escalate_to_human.
2. Else, any finding with severity CRITICAL present -> reject.
3. Else, if invoice total > $10,000 AND any WARNING-severity finding is
   present -> escalate_to_human.
4. Else -> approve.

Tightness ordering (AD-7): approve < escalate_to_human < reject.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal

from backend.core.domain import ApprovalDecision, CritiqueNote, Decision, Finding, Invoice
from backend.core.ports import QAVerdict, ReasoningPort

# A wider net than core.agents.ingestion's primary format list -- offline
# verify_field gets ONE extra, more permissive attempt before giving up,
# since it has no LLM to fall back on.
_EXTRA_DATE_FORMATS = [
    "%d %B %Y",
    "%B %Y %d",
    "%m-%d-%Y",
    "%d.%m.%Y",
]

_ESCALATE_CATEGORIES = frozenset(
    {"FRAUD_SIGNAL", "CURRENCY_MISMATCH", "DUPLICATE_INVOICE"}
)

_LARGE_INVOICE_THRESHOLD = Decimal("10000")

# Tightness ordering used by QA's monotonic-tightening rule (AD-7).
_TIGHTNESS: dict[Decision, int] = {
    "approve": 0,
    "escalate_to_human": 1,
    "reject": 2,
}


def _describe(findings: list[Finding]) -> str:
    return "; ".join(f"{f.category} — {f.message}" for f in findings)


def _decide(invoice: Invoice, findings: list[Finding]) -> tuple[Decision, str]:
    """Pure application of the decision policy. Returns (decision, rationale).

    The rationale explicitly names the findings that drove the decision, per
    spec, so it is always built from the specific finding subset that
    triggered the branch -- never the full findings list indiscriminately.
    """
    escalating = [f for f in findings if f.category in _ESCALATE_CATEGORIES]
    if escalating:
        rationale = (
            "Escalated to human review: finding(s) requiring investigative "
            f"judgment present — {_describe(escalating)}."
        )
        return "escalate_to_human", rationale

    critical = [f for f in findings if f.severity == "CRITICAL"]
    if critical:
        rationale = f"Rejected: CRITICAL finding {_describe(critical)}."
        return "reject", rationale

    warnings = [f for f in findings if f.severity == "WARNING"]
    if invoice.amount.value > _LARGE_INVOICE_THRESHOLD and warnings:
        rationale = (
            f"Escalated to human review: invoice total {invoice.amount} exceeds "
            f"$10,000 and WARNING finding(s) are present — {_describe(warnings)}."
        )
        return "escalate_to_human", rationale

    rationale = (
        "Approved: no fraud/currency-mismatch/duplicate findings, no CRITICAL "
        "findings, and either the invoice total is at or below $10,000 or no "
        "WARNING findings are present."
    )
    return "approve", rationale


class OfflineReasoningAdapter(ReasoningPort):
    """Pure deterministic rules -- zero LLM calls, zero network."""

    def draft_approval(
        self,
        invoice: Invoice,
        findings: list[Finding],
        round: int,
        critique_note: CritiqueNote | None,
    ) -> ApprovalDecision:
        decision, rationale = _decide(invoice, findings)
        if critique_note is not None:
            rationale = (
                f"{rationale} Revision per QA critique (required change: "
                f"{critique_note.required_change!r}); recomputing the policy "
                "independently still yields the same decision since findings "
                "are deterministic facts."
            )
        return ApprovalDecision(decision=decision, rationale=rationale, round=round)

    def critique(
        self, invoice: Invoice, findings: list[Finding], draft: ApprovalDecision
    ) -> QAVerdict:
        correct_decision, correct_rationale = _decide(invoice, findings)

        if _TIGHTNESS[draft.decision] >= _TIGHTNESS[correct_decision]:
            # Draft is already at least as tight as the independently
            # recomputed policy result -- concur with the draft as-is.
            return QAVerdict(action="concur", decision=draft.decision)

        # The recomputed decision is strictly tighter than the draft's --
        # tighten to it directly. Because recomputation is exact and
        # immediate for a deterministic policy, the offline adapter never
        # needs the "revise" bounce-back path (that exists primarily for
        # the online Grok adapter, where genuine judgment divergence across
        # rounds is possible); an offline QAVerdict is always either
        # "concur" or "tighten". A future offline variant could instead
        # emit "revise" with a CritiqueNote built from
        # `correct_rationale` when it wants Approval to re-derive the
        # rationale itself rather than being told the answer directly --
        # not done here since it adds a round-trip with no behavioral
        # benefit for a deterministic policy.
        del correct_rationale
        return QAVerdict(action="tighten", decision=correct_decision)

    def verify_field(self, field_name: str, raw_value: str, context: dict) -> str | None:
        """Honest about its own limits: no LLM means no genuine
        interpretation, just a wider net of the same kind of deterministic
        pattern-matching Ingestion already tried. Real judgment calls (e.g.
        resolving 'yesterday' with no reference date) correctly return
        None here -- offline mode should not fabricate an answer."""
        if field_name == "due_date":
            for fmt in _EXTRA_DATE_FORMATS:
                try:
                    return datetime.strptime(raw_value.strip(), fmt).date().isoformat()
                except ValueError:
                    continue
            return None
        if field_name == "vendor":
            # Strip a leading numeric/punctuation prefix a naive line-parser
            # may have swept in (e.g. a stray invoice/PO number glued onto
            # the vendor line), keep the value if something readable remains.
            cleaned = re.sub(r"^[\d\s#:\-.]+", "", raw_value).strip()
            return cleaned or None
        return None
