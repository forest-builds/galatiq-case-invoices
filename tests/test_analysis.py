"""Tests for the escalation analysis report: core/analysis.py's pure
aggregation, plus the get_escalation_history MCP tool and main.py
--resolve's pre_resolution_state preservation."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

import backend.main as main_module
from backend.adapters.mcp_db import InventoryLedgerMCPClient
from backend.core.analysis import build_escalation_report
from backend.core.domain import Amount, Invoice
from backend.db.seed import seed

# ---------------------------------------------------------------------------
# Pure aggregation (no DB)
# ---------------------------------------------------------------------------


def test_build_escalation_report_pending_only():
    rows = [
        {
            "invoice_number": "INV-A",
            "decision": "escalate_to_human",
            "rationale": "Escalated to human review: ... FRAUD_SIGNAL ... DUPLICATE_INVOICE ...",
            "round": 1,
            "paid": False,
            "created_at": "t1",
            "updated_at": "t1",
            "pre_resolution_state": None,
        }
    ]
    report = build_escalation_report(rows)
    assert report.total_ever_escalated == 1
    assert report.pending_count == 1
    assert report.resolved_count == 0
    assert report.records[0].status == "pending"
    assert set(report.records[0].causes) == {"FRAUD_SIGNAL", "DUPLICATE_INVOICE"}
    assert report.cause_breakdown == {"FRAUD_SIGNAL": 1, "DUPLICATE_INVOICE": 1}


def test_build_escalation_report_resolved_recovers_original_cause():
    rows = [
        {
            "invoice_number": "INV-B",
            "decision": "approve",  # overwritten by --resolve
            "rationale": "Resolved via --resolve: human decision = approve",
            "round": 1,
            "paid": True,
            "created_at": "t1",
            "updated_at": "t2",
            "pre_resolution_state": json.dumps(
                {"decision": "escalate_to_human", "rationale": "... CURRENCY_MISMATCH ...", "round": 1}
            ),
        }
    ]
    report = build_escalation_report(rows)
    assert report.resolved_count == 1
    assert report.resolved_approved == 1
    assert report.resolved_rejected == 0
    record = report.records[0]
    assert record.status == "resolved"
    assert record.human_decision == "approve"
    assert record.causes == ["CURRENCY_MISMATCH"]


def test_build_escalation_report_paid_before_duplicate_escalation_is_not_pending():
    # INV-1004-shaped row: invoice paid successfully via the normal approve
    # path, then a later duplicate submission of the same invoice_number
    # was detected as DUPLICATE_INVOICE and escalated, upserting this same
    # ledger row's `decision` to "escalate_to_human" -- but paid stays 1
    # and no human ever ran --resolve, so no pre_resolution_state audit
    # entry exists either.
    rows = [
        {
            "invoice_number": "INV-1004",
            "decision": "escalate_to_human",
            "rationale": "Escalated to human review: ... DUPLICATE_INVOICE ...",
            "round": 1,
            "paid": True,
            "created_at": "t1",
            "updated_at": "t2",
            "pre_resolution_state": None,
        }
    ]
    report = build_escalation_report(rows)

    # Not actionable via --resolve/--inbox, so it must not inflate pending_count.
    assert report.pending_count == 0
    # No human ever decided it, so it must not count as resolved either.
    assert report.resolved_count == 0
    assert report.resolved_approved == 0
    assert report.resolved_rejected == 0
    # It was genuinely escalated at least once, so it's kept in the
    # historically-accurate "ever escalated" total.
    assert report.total_ever_escalated == 1

    record = report.records[0]
    assert record.status == "paid_before_duplicate_flag"
    assert record.human_decision is None
    assert record.causes == ["DUPLICATE_INVOICE"]
    assert report.cause_breakdown == {"DUPLICATE_INVOICE": 1}


def test_build_escalation_report_empty():
    report = build_escalation_report([])
    assert report.total_ever_escalated == 0
    assert report.cause_breakdown == {}


# ---------------------------------------------------------------------------
# Integration: get_escalation_history + --resolve preserves pre-resolution state
# ---------------------------------------------------------------------------


@pytest.fixture
def ledger_with_path(tmp_path):
    db_path = str(tmp_path / "test.db")
    seed(db_path)
    client = InventoryLedgerMCPClient(db_path=db_path)
    yield client, db_path
    client.close()


def test_get_escalation_history_includes_pending_and_resolved(ledger_with_path, monkeypatch):
    ledger, db_path = ledger_with_path

    # Pending escalation. Mirrors what core/agents/payment.py's finalize
    # node does for every escalation, resolved or not: record the decision
    # and stamp an escalated_snapshot audit entry.
    ledger.record_decision("INV-PENDING", "escalate_to_human", "FRAUD_SIGNAL present", 1)
    pending_invoice = Invoice(
        invoice_number="INV-PENDING",
        vendor_raw="Other Vendor",
        vendor_parsed="Other Vendor",
        amount=Amount(value=Decimal("50")),
        due_date_raw="2026-01-01",
        line_items=[],
    )
    ledger.append_audit_log("INV-PENDING", "escalated_snapshot", pending_invoice.model_dump_json())

    # Escalated then resolved via main.py --resolve.
    ledger.record_decision("INV-RESOLVED", "escalate_to_human", "CURRENCY_MISMATCH present", 1)
    invoice = Invoice(
        invoice_number="INV-RESOLVED",
        vendor_raw="Test Vendor",
        vendor_parsed="Test Vendor",
        amount=Amount(value=Decimal("100")),
        due_date_raw="2026-01-01",
        line_items=[],
    )
    ledger.append_audit_log("INV-RESOLVED", "escalated_snapshot", invoice.model_dump_json())

    monkeypatch.setattr(main_module, "DB_PATH", db_path)
    exit_code = main_module._resolve("INV-RESOLVED", "approve")
    assert exit_code == 0

    # Never-escalated invoice must be excluded entirely.
    ledger.record_decision("INV-NEVER-ESCALATED", "approve", "fine", 1)

    history = ledger.get_escalation_history()
    invoice_numbers = {r["invoice_number"] for r in history}
    assert invoice_numbers == {"INV-PENDING", "INV-RESOLVED"}

    report = build_escalation_report(history)
    assert report.pending_count == 1
    assert report.resolved_count == 1
    assert report.resolved_approved == 1

    resolved_record = next(r for r in report.records if r.invoice_number == "INV-RESOLVED")
    assert resolved_record.causes == ["CURRENCY_MISMATCH"]
    assert resolved_record.human_decision == "approve"

    pending_record = next(r for r in report.records if r.invoice_number == "INV-PENDING")
    assert pending_record.causes == ["FRAUD_SIGNAL"]
    assert pending_record.human_decision is None
