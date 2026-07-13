"""Tests for the escalation inbox (list_pending_escalations MCP tool +
main.py --inbox), added on top of the AD-4 6-tool baseline."""

from __future__ import annotations

import pytest

from backend.adapters.mcp_db import InventoryLedgerMCPClient
from backend.db.seed import seed


@pytest.fixture
def fresh_ledger(tmp_path):
    db_path = str(tmp_path / "test.db")
    seed(db_path)
    client = InventoryLedgerMCPClient(db_path=db_path)
    yield client
    client.close()


def test_list_pending_escalations_excludes_paid_and_non_escalated(fresh_ledger):
    fresh_ledger.record_decision("INV-ESC-PENDING", "escalate_to_human", "needs review", 1)
    fresh_ledger.record_decision("INV-ESC-PAID", "escalate_to_human", "resolved and paid", 1)
    fresh_ledger.finalize_payment("INV-ESC-PAID", [])
    fresh_ledger.record_decision("INV-APPROVED", "approve", "fine", 1)
    fresh_ledger.record_decision("INV-REJECTED", "reject", "no good", 1)

    pending = fresh_ledger.list_pending_escalations()

    assert {r["invoice_number"] for r in pending} == {"INV-ESC-PENDING"}
    assert pending[0]["rationale"] == "needs review"
    assert pending[0]["round"] == 1


def test_list_pending_escalations_empty_when_none_pending(fresh_ledger):
    fresh_ledger.record_decision("INV-APPROVED", "approve", "fine", 1)
    assert fresh_ledger.list_pending_escalations() == []
