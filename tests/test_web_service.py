"""Tests for the web service layer's smart-surfacing additions:
enriched inbox (vendor/amount/primary_reason), stored_result (stored
outcome without re-running), and reset_demo (fresh seeded ledger).

These drive frontend.service directly against a temp DB, with
service.DB_PATH / service.REPORTS_DIR redirected per test so nothing
touches the real inventory.db or reports/.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from backend.core.domain import Amount, Invoice
from backend.db.seed import seed
from frontend import service


@pytest.fixture
def temp_env(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test.db")
    reports_dir = tmp_path / "reports"
    seed(db_path)
    monkeypatch.setattr(service, "DB_PATH", db_path)
    monkeypatch.setattr(service, "REPORTS_DIR", reports_dir)
    return db_path, reports_dir


def _escalate_with_snapshot(db_path, invoice_number, rationale, invoice):
    from backend.adapters.mcp_db import InventoryLedgerMCPClient

    with InventoryLedgerMCPClient(db_path=db_path) as ledger:
        ledger.record_decision(invoice_number, "escalate_to_human", rationale, 1)
        ledger.append_audit_log(invoice_number, "escalated_snapshot", invoice.model_dump_json())


def _sample_invoice(invoice_number="INV-1003", vendor="Acme Corp", value="12500.00", currency="USD"):
    return Invoice(
        invoice_number=invoice_number,
        vendor_raw=vendor,
        vendor_parsed=vendor,
        amount=Amount(value=Decimal(value), currency=currency),
        due_date_raw="2026-01-01",
    )


# -- enriched inbox --------------------------------------------------------


def test_pending_escalations_includes_vendor_amount_primary_reason(temp_env):
    db_path, _ = temp_env
    invoice = _sample_invoice(value="12500.00")
    rationale = (
        "Escalated to human review: fraud or currency/duplicate judgment present "
        "- DUPLICATE_INVOICE - already in ledger; PRICE_DEVIATION - off band."
    )
    _escalate_with_snapshot(db_path, "INV-1003", rationale, invoice)

    inbox = service.pending_escalations()

    assert len(inbox) == 1
    item = inbox[0]
    assert item["invoice_number"] == "INV-1003"
    assert item["vendor"] == "Acme Corp"
    assert item["amount"] == {"value": "12500.00", "currency": "USD"}
    # DUPLICATE_INVOICE outranks PRICE_DEVIATION in the priority order.
    assert item["primary_reason"] == "DUPLICATE_INVOICE"
    assert item["escalated_at"] == item["created_at"]
    assert item["rationale"] == rationale


def test_pending_escalations_primary_reason_fallback(temp_env):
    db_path, _ = temp_env
    invoice = _sample_invoice(invoice_number="INV-2001")
    _escalate_with_snapshot(db_path, "INV-2001", "needs a second look", invoice)

    item = service.pending_escalations()[0]
    assert item["primary_reason"] == "NEEDS_REVIEW"


# -- stored_result ---------------------------------------------------------


def test_stored_result_not_processed_when_absent(temp_env):
    result = service.stored_result("invoice_9999.txt")
    assert result == {"processed": False}


def test_stored_result_returns_stored_escalation_outcome(temp_env):
    db_path, _ = temp_env
    invoice = _sample_invoice(invoice_number="INV-1003", vendor="Acme Corp", value="12500.00")
    rationale = "Escalated to human review - DUPLICATE_INVOICE - already in ledger."
    _escalate_with_snapshot(db_path, "INV-1003", rationale, invoice)

    result = service.stored_result("invoice_1003.txt")

    assert result["processed"] is True
    assert result["invoice_number"] == "INV-1003"
    assert result["decision"] == "escalate_to_human"
    assert result["status"] == "escalated"
    assert result["rationale"] == rationale
    assert result["invoice"]["vendor"] == "Acme Corp"
    assert result["invoice"]["amount"] == "12500.00 USD"
    assert isinstance(result["findings"], list)


def test_stored_result_approved_without_snapshot(temp_env):
    from backend.adapters.mcp_db import InventoryLedgerMCPClient

    db_path, _ = temp_env
    with InventoryLedgerMCPClient(db_path=db_path) as ledger:
        ledger.record_decision("INV-1005", "approve", "Approved: clean invoice.", 1)

    result = service.stored_result("invoice_1005.txt")
    assert result["processed"] is True
    assert result["decision"] == "approve"
    assert result["status"] == "approved"


# -- reset_demo ------------------------------------------------------------


def test_reset_demo_returns_to_seeded_state(temp_env):
    from backend.adapters.mcp_db import InventoryLedgerMCPClient

    db_path, reports_dir = temp_env
    invoice = _sample_invoice(invoice_number="INV-1003")
    _escalate_with_snapshot(db_path, "INV-1003", "DUPLICATE_INVOICE - already in ledger.", invoice)
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "INV-1003.json").write_text("{}")

    # Precondition: something is pending.
    assert len(service.pending_escalations()) == 1

    assert service.reset_demo() == {"ok": True}

    # Ledger wiped, reports cleared, inventory reseeded.
    assert service.pending_escalations() == []
    assert not (reports_dir / "INV-1003.json").exists()
    with InventoryLedgerMCPClient(db_path=db_path) as ledger:
        assert ledger.check_stock("WidgetA", 1).in_stock is True

    # Idempotent: a second reset is safe.
    assert service.reset_demo() == {"ok": True}


def test_reset_demo_idempotent_on_missing_db(tmp_path, monkeypatch):
    db_path = str(tmp_path / "never_created.db")
    monkeypatch.setattr(service, "DB_PATH", db_path)
    monkeypatch.setattr(service, "REPORTS_DIR", tmp_path / "reports")

    assert service.reset_demo() == {"ok": True}


# -- upload ------------------------------------------------------------------


@pytest.fixture
def temp_upload_dir(tmp_path, monkeypatch):
    """Redirect UPLOAD_DIR to a scratch directory so upload tests never
    touch the real data/uploads/. INVOICE_DIR stays pointed at the real
    fixtures -- several tests below need genuine sample-file collisions."""
    upload_dir = tmp_path / "uploads"
    monkeypatch.setattr(service, "UPLOAD_DIR", upload_dir)
    return upload_dir


def test_save_upload_writes_file_and_returns_row(temp_env, temp_upload_dir):
    row = service.save_upload("my_invoice.json", b'{"invoice_number": "INV-9001"}')

    assert (temp_upload_dir / "my_invoice.json").read_bytes() == b'{"invoice_number": "INV-9001"}'
    assert row["filename"] == "my_invoice.json"
    assert row["format"] == "json"
    assert row["source"] == "uploaded"
    assert row["status"] == "unprocessed"


def test_save_upload_rejects_path_traversal(temp_env, temp_upload_dir):
    with pytest.raises(service.UploadError):
        service.save_upload("../escape.json", b"{}")
    with pytest.raises(service.UploadError):
        service.save_upload("sub/dir.json", b"{}")
    assert not temp_upload_dir.exists() or not any(temp_upload_dir.iterdir())


def test_save_upload_rejects_unknown_extension(temp_env, temp_upload_dir):
    with pytest.raises(service.UploadError, match="Unsupported file type"):
        service.save_upload("invoice.exe", b"whatever")


def test_save_upload_rejects_empty_file(temp_env, temp_upload_dir):
    with pytest.raises(service.UploadError, match="Empty file"):
        service.save_upload("empty.txt", b"")


def test_save_upload_rejects_oversized_file(temp_env, temp_upload_dir):
    monkeypatch_size = service._MAX_UPLOAD_BYTES
    try:
        service._MAX_UPLOAD_BYTES = 10
        with pytest.raises(service.UploadError, match="too large"):
            service.save_upload("big.txt", b"x" * 11)
    finally:
        service._MAX_UPLOAD_BYTES = monkeypatch_size


def test_save_upload_rejects_name_collision_with_sample_fixture(temp_env, temp_upload_dir):
    # invoice_1001.txt is a real file in the case's sample set (data/invoices/).
    with pytest.raises(service.UploadError, match="already exists"):
        service.save_upload("invoice_1001.txt", b"whatever")


def test_save_upload_rejects_name_collision_with_prior_upload(temp_env, temp_upload_dir):
    service.save_upload("dup.txt", b"first")
    with pytest.raises(service.UploadError, match="already exists"):
        service.save_upload("dup.txt", b"second")


def test_list_invoices_includes_uploads_tagged_by_source(temp_env, temp_upload_dir):
    service.save_upload("extra_invoice.txt", b"Inv #: 9999\nVendor: Test\n")

    by_filename = {r["filename"]: r for r in service.list_invoices()}

    assert by_filename["extra_invoice.txt"]["source"] == "uploaded"
    # Sample fixtures are still listed and correctly tagged.
    assert by_filename["invoice_1001.txt"]["source"] == "sample"


def test_validate_filename_finds_uploaded_file(temp_env, temp_upload_dir):
    service.save_upload("findme.txt", b"Inv #: 1\n")
    path = service.validate_filename("findme.txt")
    assert path == temp_upload_dir / "findme.txt"


def test_validate_filename_still_rejects_path_traversal(temp_env, temp_upload_dir):
    with pytest.raises(service.WebRunError):
        service.validate_filename("../data/invoices/invoice_1001.txt")


def test_status_resolves_for_uploaded_file_with_no_digits_in_name(temp_env, temp_upload_dir):
    from backend.adapters.mcp_db import InventoryLedgerMCPClient

    # An uploaded file's name has no relation to its invoice number, so
    # filename-digit-guessing (_candidate_invoice_numbers) can't find it --
    # only the run-time filename index (_remember_filename) can.
    service.save_upload("my_northwind_bill.txt", b"Inv #: INV-9500\nVendor: Northwind\n")
    with InventoryLedgerMCPClient(db_path=temp_env[0]) as ledger:
        ledger.record_decision("INV-9500", "reject", "Rejected: bad total.", 1)

    service._remember_filename("my_northwind_bill.txt", "INV-9500")
    by_filename = {r["filename"]: r for r in service.list_invoices()}

    assert by_filename["my_northwind_bill.txt"]["invoice_number"] == "INV-9500"
    assert by_filename["my_northwind_bill.txt"]["status"] == "rejected"


def test_filename_index_cleared_by_reset_demo(temp_env, temp_upload_dir):
    _, reports_dir = temp_env
    service.save_upload("odd_name.txt", b"Inv #: INV-7001\n")
    service._remember_filename("odd_name.txt", "INV-7001")
    assert service._indexed_invoice_number("odd_name.txt") == "INV-7001"

    service.reset_demo()

    # reset_demo() rmtree's REPORTS_DIR, which the index deliberately lives
    # inside of -- no separate index-clearing path needed.
    assert not (reports_dir / ".filename_index.json").exists()
    assert service._indexed_invoice_number("odd_name.txt") is None
