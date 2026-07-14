"""Escalation analysis report (offline, human-reviewed summary only).

Deliberately NOT a self-tuning/self-improving loop: this module only
aggregates and displays what already happened via `main.py
--escalation-report`. It never feeds back into Approval/QA thresholds or
prompts -- any such automation is out of scope, since silently adjusting
decisioning policy on a financial pipeline needs a human to review and
approve each change, not code doing it to itself. See the architecture
spine's Deferred section.

Pure aggregation over rows shaped like
`InventoryLedgerPort.get_escalation_history()`'s return value -- no I/O,
so it's fully unit-testable with plain dicts.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import get_args

from backend.core.domain import FindingCategory

_KNOWN_CATEGORIES: tuple[str, ...] = get_args(FindingCategory)


@dataclass
class EscalationRecord:
    invoice_number: str
    status: str  # "pending" | "resolved" | "paid_before_duplicate_flag"
    human_decision: str | None  # "approve" | "reject", or None while pending
    original_rationale: str
    round: int
    created_at: str
    updated_at: str
    causes: list[str] = field(default_factory=list)


@dataclass
class EscalationReport:
    total_ever_escalated: int
    pending_count: int
    resolved_count: int
    resolved_approved: int
    resolved_rejected: int
    cause_breakdown: dict[str, int]
    records: list[EscalationRecord]


def _extract_causes(rationale: str) -> list[str]:
    """Escalation rationales always name the driving findings by category
    (see adapters/reasoning/{grok,offline}.py) -- a substring scan against
    the fixed FindingCategory vocabulary is sufficient, no NLP needed."""
    return [c for c in _KNOWN_CATEGORIES if c in rationale]


def build_escalation_report(rows: list[dict]) -> EscalationReport:
    """rows: as returned by InventoryLedgerPort.get_escalation_history() --
    one row per invoice that was escalated at least once. A row with a
    non-null "pre_resolution_state" has since been resolved via
    `main.py --resolve`; its original escalation rationale is recovered
    from that snapshot rather than the (by-then overwritten) current
    ledger rationale.
    """
    records: list[EscalationRecord] = []
    cause_breakdown: dict[str, int] = {}
    resolved_approved = 0
    resolved_rejected = 0

    for row in rows:
        pre_resolution_raw = row.get("pre_resolution_state")
        if pre_resolution_raw:
            pre = json.loads(pre_resolution_raw)
            original_rationale = pre.get("rationale") or ""
            status = "resolved"
            human_decision = row["decision"]
            if human_decision == "approve":
                resolved_approved += 1
            elif human_decision == "reject":
                resolved_rejected += 1
        elif row.get("paid"):
            # Paid-then-duplicate-escalated: the invoice was already paid
            # via the normal approve path, and only later did a duplicate
            # submission of the same invoice_number get ingested, detected
            # as DUPLICATE_INVOICE, and escalated -- overwriting this row's
            # `decision` column to "escalate_to_human" without any human
            # ever running `--resolve` (so no pre_resolution_state audit
            # entry exists either). `--resolve` refuses to touch a row
            # that's already paid (see main.py's `_resolve()`: it returns
            # early with "already paid -- nothing to resolve"), and
            # `list_pending_escalations()` / `--inbox` correctly exclude
            # it (`WHERE paid = 0`). So this row is neither an actionable
            # "pending" item nor a human-"resolved" one -- give it its own
            # honest status instead of miscounting it as pending.
            original_rationale = row.get("rationale") or ""
            status = "paid_before_duplicate_flag"
            human_decision = None
        else:
            original_rationale = row.get("rationale") or ""
            status = "pending"
            human_decision = None

        causes = _extract_causes(original_rationale)
        for category in causes:
            cause_breakdown[category] = cause_breakdown.get(category, 0) + 1

        records.append(
            EscalationRecord(
                invoice_number=row["invoice_number"],
                status=status,
                human_decision=human_decision,
                original_rationale=original_rationale,
                round=row["round"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                causes=causes,
            )
        )

    resolved_count = resolved_approved + resolved_rejected
    return EscalationReport(
        # "paid_before_duplicate_flag" rows are kept here: the invoice was
        # genuinely escalated at least once, so this remains a historically
        # accurate count of every invoice that ever tripped an escalation.
        total_ever_escalated=len(records),
        # ...but they're excluded here (by not matching "pending"): they
        # aren't actionable via --resolve/--inbox, so counting them would
        # inflate the "pending" number above what a human can actually work
        # through (this is the bug this module used to have).
        pending_count=sum(1 for r in records if r.status == "pending"),
        resolved_count=resolved_count,
        resolved_approved=resolved_approved,
        resolved_rejected=resolved_rejected,
        cause_breakdown=dict(sorted(cause_breakdown.items(), key=lambda kv: -kv[1])),
        records=records,
    )
