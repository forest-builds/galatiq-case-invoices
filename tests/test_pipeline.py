"""Golden matrix + supporting tests for the invoice pipeline.

Golden matrix runs against a FRESH temp DB per test case (deterministic,
offline reasoning) -- this is deliberately isolated from main.py --all's
realistic cumulative-inventory behavior (see spec Verification notes).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from backend.adapters.mcp_db import InventoryLedgerMCPClient
from backend.adapters.parsers import parse_invoice
from backend.adapters.payment import MockPaymentAdapter
from backend.adapters.reasoning.offline import OfflineReasoningAdapter
from backend.core.agents.ingestion import build_invoice_from_raw
from backend.core.agents.qa_critic import make_qa_node
from backend.core.agents.validation import make_validation_node
from backend.core.domain import Amount, ApprovalDecision, Finding, GraphState, Invoice
from backend.core.ports import InvoiceSourcePort, QAVerdict, ReasoningPort
from backend.db.seed import seed
from tests.fixtures.expected_outcomes import EXPECTED_OUTCOMES

from backend.core.graph import run_invoice

INVOICE_DIR = Path("data/invoices")
_INVOICE_SUFFIXES = {".txt", ".csv", ".json", ".xml", ".pdf", ".xlsx", ".xlsm"}
ALL_INVOICE_FILES = sorted(
    p.name for p in INVOICE_DIR.glob("*") if p.suffix.lower() in _INVOICE_SUFFIXES
)


class RoutingSource(InvoiceSourcePort):
    def parse(self, path: str):
        return parse_invoice(path)


@pytest.fixture
def fresh_ledger(tmp_path):
    db_path = str(tmp_path / "test.db")
    seed(db_path)
    client = InventoryLedgerMCPClient(db_path=db_path)
    yield client
    client.close()


@pytest.fixture
def offline():
    return OfflineReasoningAdapter()


@pytest.fixture
def payment():
    return MockPaymentAdapter()


def _run(path: str, ledger, reasoning, payment) -> GraphState:
    return run_invoice(path, RoutingSource(), ledger, reasoning, reasoning, payment)


# ---------------------------------------------------------------------------
# Golden matrix
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("filename,expected", list(EXPECTED_OUTCOMES.items()))
def test_golden_matrix(filename, expected, fresh_ledger, offline, payment):
    path = str(INVOICE_DIR / filename)
    state = _run(path, fresh_ledger, offline, payment)
    assert state.approval_decision is not None

    found = {f.category for f in state.findings}
    assert state.approval_decision.decision == expected.decision, (
        f"{filename}: expected decision={expected.decision!r}, got "
        f"{state.approval_decision.decision!r}. findings={sorted(found)}"
    )
    missing = set(expected.must_findings) - found
    assert not missing, f"{filename}: missing required findings {missing}; got {sorted(found)}"


# ---------------------------------------------------------------------------
# Duplicate detection (AD-9) -- 1004 then 1004_revised on the SAME db
# ---------------------------------------------------------------------------


def test_duplicate_invoice_detected(fresh_ledger, offline, payment):
    state1 = _run(str(INVOICE_DIR / "invoice_1004.json"), fresh_ledger, offline, payment)
    assert state1.approval_decision.decision == "approve"

    state2 = _run(str(INVOICE_DIR / "invoice_1004_revised.json"), fresh_ledger, offline, payment)
    assert state2.approval_decision.decision == "escalate_to_human"
    assert any(f.category == "DUPLICATE_INVOICE" for f in state2.findings)


def test_finalize_payment_refuses_double_payment(fresh_ledger):
    fresh_ledger.record_decision("TEST-DUP-PAY", "approve", "test", 1)
    result1 = fresh_ledger.finalize_payment("TEST-DUP-PAY", [{"item_name": "WidgetA", "quantity": 1}])
    assert result1.paid is True

    result2 = fresh_ledger.finalize_payment("TEST-DUP-PAY", [{"item_name": "WidgetA", "quantity": 1}])
    assert result2.paid is False
    assert result2.reason == "already_paid"


def test_payment_adapter_deduplicates_by_invoice_number():
    payment = MockPaymentAdapter()
    amount = Amount(value=Decimal("250.00"))

    first = payment.pay("INV-IDEMPOTENT", "Acme Supply", amount)
    retry = payment.pay("INV-IDEMPOTENT", "Acme Supply", amount)

    assert retry == first
    assert payment.transfer_count == 1


def test_pipeline_uses_invoice_number_as_payment_idempotency_key(
    fresh_ledger, offline, payment
):
    state = _run(
        str(INVOICE_DIR / "invoice_1004.json"),
        fresh_ledger,
        offline,
        payment,
    )

    assert state.invoice is not None
    assert state.approval_decision.decision == "approve"
    assert payment.processed_keys == {state.invoice.invoice_number}


# ---------------------------------------------------------------------------
# Ingestion never raises (AD-11) -- every fixture, deterministic layer only
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("filename", ALL_INVOICE_FILES)
def test_ingestion_never_raises(filename):
    path = str(INVOICE_DIR / filename)
    raw = parse_invoice(path)
    invoice = build_invoice_from_raw(raw)
    assert invoice.invoice_number


# ---------------------------------------------------------------------------
# Code-enforced CRITICAL floor (AD-7) -- independent of adapter correctness
# ---------------------------------------------------------------------------


class _AlwaysConcursStub(ReasoningPort):
    """Deliberately wrong: concurs with whatever draft it's given, even
    with CRITICAL findings present. Proves the floor in qa_critic.py is
    code-enforced, not merely a property of a well-behaved adapter."""

    def draft_approval(self, invoice, findings, round, critique_note):  # noqa: A002
        raise NotImplementedError

    def critique(self, invoice, findings, draft):
        return QAVerdict(action="concur", decision=draft.decision)

    def verify_field(self, field_name, raw_value, context):
        raise NotImplementedError


def test_critical_floor_override(fresh_ledger):
    invoice = Invoice(
        invoice_number="TEST-FLOOR",
        vendor_raw="Test Vendor",
        vendor_parsed="Test Vendor",
        amount=Amount(value=Decimal("100")),
        due_date_raw="2026-01-01",
        due_date_parsed=None,
        line_items=[],
    )
    findings = [Finding(category="STOCK_EXCEEDED", severity="CRITICAL", message="test", raw_evidence={})]
    draft = ApprovalDecision(decision="approve", rationale="incorrectly approved despite CRITICAL finding", round=1)
    state = GraphState(invoice=invoice, findings=findings, approval_decision=draft, source_path="test")

    bad_reasoning = _AlwaysConcursStub()
    qa_node = make_qa_node(bad_reasoning, bad_reasoning, fresh_ledger)
    result = qa_node(state)

    assert result["approval_decision"].decision == "escalate_to_human"


class _AlwaysLoosensStub(ReasoningPort):
    """Deliberately hostile: always claims action="tighten" while actually
    returning the loosest possible decision ("approve"), regardless of the
    draft it's given. Proves the tighten-only clamp in qa_critic.py is
    code-enforced, not merely a property of a well-behaved adapter."""

    def draft_approval(self, invoice, findings, round, critique_note):  # noqa: A002
        raise NotImplementedError

    def critique(self, invoice, findings, draft):
        return QAVerdict(action="tighten", decision="approve")

    def verify_field(self, field_name, raw_value, context):
        raise NotImplementedError


def test_tighten_only_floor_prevents_loosening(fresh_ledger):
    invoice = Invoice(
        invoice_number="TEST-LOOSEN",
        vendor_raw="Test Vendor",
        vendor_parsed="Test Vendor",
        amount=Amount(value=Decimal("100")),
        due_date_raw="2026-01-01",
        due_date_parsed=None,
        line_items=[],
    )
    findings = [Finding(category="PRICE_DEVIATION", severity="WARNING", message="test", raw_evidence={})]
    draft = ApprovalDecision(decision="escalate_to_human", rationale="correctly escalated", round=1)
    state = GraphState(invoice=invoice, findings=findings, approval_decision=draft, source_path="test")

    hostile_reasoning = _AlwaysLoosensStub()
    qa_node = make_qa_node(hostile_reasoning, hostile_reasoning, fresh_ledger)
    result = qa_node(state)

    assert result["approval_decision"].decision == "escalate_to_human"


# ---------------------------------------------------------------------------
# Ingestion repair loop (AD-6) -- synthetic, since real fixtures all parse
# cleanly on the first pass
# ---------------------------------------------------------------------------


def test_validation_triggers_repair_loop_for_repairable_vendor(fresh_ledger):
    invoice = Invoice(
        invoice_number="TEST-REPAIR",
        vendor_raw="4471 Some Corp",  # contains a digit -> repairable
        vendor_parsed=None,
        amount=Amount(value=Decimal("100")),
        due_date_raw="2026-01-01",
        due_date_parsed=date(2026, 1, 1),
        line_items=[],
    )
    state = GraphState(invoice=invoice, ingestion_repair_count=0, source_path="test")
    validation_node = make_validation_node(fresh_ledger)
    result = validation_node(state)

    assert result["stage"] == "ingestion"
    assert result["ingestion_repair_count"] == 1
    assert result["repair_targets"] == ["vendor"]


def test_validation_does_not_loop_on_unparseable_relative_date(fresh_ledger):
    """'yesterday' has no digits -- must NOT trigger a repair loop, since
    no amount of retrying could resolve it; it should surface as a
    DATA_INTEGRITY finding immediately instead."""
    invoice = Invoice(
        invoice_number="TEST-NOREPAIR",
        vendor_raw="Some Corp",
        vendor_parsed="Some Corp",
        amount=Amount(value=Decimal("100")),
        due_date_raw="yesterday",
        due_date_parsed=None,
        line_items=[],
    )
    state = GraphState(invoice=invoice, ingestion_repair_count=0, source_path="test")
    validation_node = make_validation_node(fresh_ledger)
    result = validation_node(state)

    assert result["stage"] == "approval"
    assert any(f.category == "DATA_INTEGRITY" for f in result["findings"])


# ---------------------------------------------------------------------------
# Ingestion field verification (AD-3's "agent verification" promise) --
# proves a repair round actually changes the outcome, not just burns a
# round re-running the identical deterministic parse.
# ---------------------------------------------------------------------------


class _StubSource(InvoiceSourcePort):
    """Returns a fixed RawExtraction with a vendor line a naive parser
    might mangle (a stray reference number glued onto the vendor field)."""

    def parse(self, path: str):
        from backend.core.domain import RawExtraction, RawLineItem

        return RawExtraction(
            invoice_number="TEST-VERIFY",
            vendor="4471 Acme Supply Co",
            due_date="2026-03-01",
            currency="USD",
            line_items=[RawLineItem(raw_name="WidgetA", quantity=1, unit_price="250.00")],
            totals={"total": "250.00"},
            source_path=path,
            source_format="test",
        )


def test_ingestion_repair_round_actually_changes_the_result(offline):
    """Without a repair round: vendor_parsed is the raw '4471 Acme Supply
    Co' string verbatim (no cleanup happens on the deterministic-only
    first pass -- that's intentional, see build_invoice_from_raw). With a
    repair round naming 'vendor': verify_field actually resolves it to a
    cleaner value, proving the retry does real work instead of silently
    reproducing the first pass."""
    from backend.core.agents.ingestion import make_ingestion_node

    node = make_ingestion_node(_StubSource(), offline, offline)

    first_pass = node(GraphState(source_path="x", repair_targets=[]))
    assert first_pass["invoice"].vendor_parsed == "4471 Acme Supply Co"

    repair_pass = node(GraphState(source_path="x", ingestion_repair_count=1, repair_targets=["vendor"]))
    assert repair_pass["invoice"].vendor_parsed == "Acme Supply Co"
    assert repair_pass["repair_targets"] == []
    assert any("resolved via repair pass" in n for n in repair_pass["invoice"].raw_extraction_notes)
