"""Adversarial / degenerate-input tests: malicious values, wrong types,
lying extensions, broken bytes, hostile filenames.

The contract under test: no input may crash the pipeline into an undefined
state, and no degenerate input may ever reach payment. Structurally
unreadable files raise the typed InvoiceSourceError (a PortError, caught by
the CLI boundary in main.py); everything else must flow through to a
deterministic reject/escalate with findings.

Synthetic fixture files live in tests/data/ -- data/invoices/ stays the
case's untouched sample set.
"""

from __future__ import annotations

import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from backend.adapters.mcp_db import InventoryLedgerMCPClient
from backend.adapters.parsers import parse_invoice
from backend.adapters.parsers._detect import detect_format
from backend.adapters.payment import MockPaymentAdapter
from backend.adapters.reasoning.offline import OfflineReasoningAdapter
from backend.core.agents.ingestion import build_invoice_from_raw
from backend.core.errors import InvoiceSourceError
from backend.core.graph import run_invoice
from backend.core.ports import InvoiceSourcePort
from backend.db.seed import seed

INVOICE_DIR = Path("data/invoices")
TEST_DATA = Path("tests/data")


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


def _run(path: str, ledger, reasoning, payment):
    return run_invoice(str(path), RoutingSource(), ledger, reasoning, reasoning, payment)


# ---------------------------------------------------------------------------
# 1. Structurally broken bytes -- typed InvoiceSourceError, never a paid
#    invoice and never an untyped crash
# ---------------------------------------------------------------------------


def test_empty_json_file_raises_typed_error(tmp_path):
    empty = tmp_path / "empty.json"
    empty.write_bytes(b"")
    with pytest.raises(InvoiceSourceError):
        parse_invoice(str(empty))


def test_truncated_pdf_bytes_raise_typed_error(tmp_path):
    """Valid %PDF magic (so the sniffer routes it to the PDF parser) but
    the body is cut off mid-object -- must surface as InvoiceSourceError,
    not a raw pdfminer/pdfplumber exception."""
    trunc = tmp_path / "truncated.pdf"
    trunc.write_bytes(b"%PDF-1.4\n1 0 obj<< /Type /Catalog")
    with pytest.raises(InvoiceSourceError):
        parse_invoice(str(trunc))


def test_malformed_truncated_json_raises_typed_error():
    with pytest.raises(InvoiceSourceError):
        parse_invoice(str(TEST_DATA / "malformed_truncated.json"))


def test_json_top_level_array_raises_typed_error():
    """Valid JSON, wrong shape (array instead of object) -- structurally
    unrecoverable, so the typed raise is correct (AD-15), not a silent
    best-effort parse of the first element."""
    with pytest.raises(InvoiceSourceError):
        parse_invoice(str(TEST_DATA / "top_level_array.json"))


def test_malformed_xml_raises_typed_error():
    with pytest.raises(InvoiceSourceError):
        parse_invoice(str(TEST_DATA / "malformed_unclosed.xml"))


def test_whitespace_only_txt_fails_closed_through_pipeline(fresh_ledger, offline, payment):
    """A .txt of pure whitespace parses to an all-empty RawExtraction --
    the pipeline must reject on DATA_INTEGRITY, never pay."""
    blank = Path("tests/data") / "_generated_whitespace.txt"
    try:
        blank.write_text("   \n\t\n   \n")
        state = _run(blank, fresh_ledger, offline, payment)
        assert state.approval_decision is not None
        assert state.approval_decision.decision == "reject"
        assert any(f.category == "DATA_INTEGRITY" for f in state.findings)
        assert payment.transfer_count == 0
    finally:
        blank.unlink(missing_ok=True)


def test_empty_extensionless_file_is_quarantined(tmp_path):
    ghost = tmp_path / "ghost"
    ghost.write_bytes(b"")
    raw = parse_invoice(str(ghost))
    assert raw.source_format == "quarantine"
    assert any(n.startswith("QUARANTINE:") for n in raw.notes)


# ---------------------------------------------------------------------------
# 2. CSV robustness: BOM and quoted commas
# ---------------------------------------------------------------------------


def test_vertical_csv_with_utf8_bom_parses_every_field(fresh_ledger, offline, payment):
    """Regression for a real bug: with encoding='utf-8' the BOM survived
    into the first header cell ('\\ufefffield'), the vertical layout
    mis-detected as the wide layout, and every field of a perfectly valid
    invoice was silently lost (invoice_number None, zero line items).
    Fixed by reading CSV with utf-8-sig."""
    path = TEST_DATA / "invoice_bom_vertical.csv"
    raw = parse_invoice(str(path))
    assert raw.invoice_number == "INV-BOM-1"
    assert raw.vendor == "Windows Export GmbH"
    assert len(raw.line_items) == 1
    assert raw.line_items[0].raw_name == "WidgetA"
    assert raw.totals.get("total") == 500.0

    state = _run(path, fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "approve"


def test_wide_csv_with_quoted_commas_in_vendor(fresh_ledger, offline, payment):
    """'Acme Widgets, Inc.' -- the comma inside the quoted cell must not
    shift columns or split the vendor name."""
    path = TEST_DATA / "invoice_quoted_commas.csv"
    raw = parse_invoice(str(path))
    assert raw.invoice_number == "INV-QC-1"
    assert raw.vendor == "Acme Widgets, Inc."
    assert [li.raw_name for li in raw.line_items] == ["WidgetA", "WidgetB"]

    state = _run(path, fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "approve"
    assert state.invoice.vendor_parsed == "Acme Widgets, Inc."


# ---------------------------------------------------------------------------
# 3. Lying extensions / hostile paths
# ---------------------------------------------------------------------------


def test_json_content_in_csv_extension_routes_by_content(fresh_ledger, offline, payment):
    """A .csv file whose bytes are actually JSON: content sniff must win,
    the mismatch must be noted, and the invoice must still process."""
    path = TEST_DATA / "json_in_disguise.csv"
    detection = detect_format(str(path))
    assert detection.format == "json"
    assert detection.extension_mismatch is True

    raw = parse_invoice(str(path))
    assert raw.source_format == "json"
    assert raw.invoice_number == "INV-DISGUISE-1"
    assert any(n.startswith("FORMAT_MISMATCH:") for n in raw.notes)

    state = _run(path, fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "approve"


def test_path_with_spaces_and_unicode_dirname(tmp_path, fresh_ledger, offline, payment):
    weird_dir = tmp_path / "inbox drop — «today's batch»"
    weird_dir.mkdir()
    dest = weird_dir / "invoice copy 1004 (final) .json"
    shutil.copy(INVOICE_DIR / "invoice_1004.json", dest)

    state = _run(dest, fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "approve"
    assert state.invoice.invoice_number == "INV-1004"


# ---------------------------------------------------------------------------
# 4. Wrong JSON types -- coerce where mechanical, note where not
# ---------------------------------------------------------------------------


def test_string_typed_numeric_fields_are_coerced():
    """quantity '2' / unit_price '250.00' / totals as strings: pure
    mechanical coercion, must land as exact Decimals with no float drift."""
    raw = parse_invoice(str(TEST_DATA / "invoice_string_types.json"))
    invoice = build_invoice_from_raw(raw)
    assert invoice.line_items[0].quantity == 2
    assert invoice.line_items[0].unit_price.value == Decimal("250.00")
    assert invoice.line_items[0].line_amount.value == Decimal("500.00")
    assert invoice.amount.value == Decimal("500.00")


def test_string_typed_invoice_processes_end_to_end(fresh_ledger, offline, payment):
    state = _run(TEST_DATA / "invoice_string_types.json", fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "approve"
    assert not any(f.category == "MATH_MISMATCH" for f in state.findings)


def test_line_items_as_dict_is_noted_and_does_not_crash(fresh_ledger, offline, payment):
    """line_items as an object instead of a list: the parser must capture
    the anomaly as a note (AD-11), not raise -- and the stated total then
    has no line items backing it, which the math check must flag."""
    path = TEST_DATA / "invoice_dict_line_items.json"
    raw = parse_invoice(str(path))
    assert raw.line_items == []
    assert any("unrecognized 'line_items' shape" in n for n in raw.notes)

    state = _run(path, fresh_ledger, offline, payment)
    assert state.approval_decision is not None
    assert any(f.category == "MATH_MISMATCH" for f in state.findings)


# ---------------------------------------------------------------------------
# 5. Degenerate amounts and quantities -- never payable
# ---------------------------------------------------------------------------


def test_negative_total_is_rejected_and_never_paid(fresh_ledger, offline, payment):
    """Regression for a real bug: a negative-total invoice previously
    sailed through the WARNING-only policy branches, was auto-approved,
    and MockPaymentAdapter 'paid' -500.00 USD -- an unauthorized-refund
    vector. Validation now stamps a CRITICAL DATA_INTEGRITY finding for
    any non-positive total."""
    state = _run(TEST_DATA / "invoice_negative_total.json", fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "reject"
    assert any(
        f.category == "DATA_INTEGRITY" and "not a positive amount" in f.message
        for f in state.findings
    )
    assert payment.transfer_count == 0


def test_zero_total_is_rejected_and_never_paid(fresh_ledger, offline, payment):
    state = _run(TEST_DATA / "invoice_zero_total.json", fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "reject"
    assert any(
        f.category == "DATA_INTEGRITY" and "not a positive amount" in f.message
        for f in state.findings
    )
    assert payment.transfer_count == 0


def test_zero_quantity_line_item_is_rejected(fresh_ledger, offline, payment):
    """quantity <= 0 is CRITICAL DATA_INTEGRITY (fixture 1009 covers the
    negative case; this pins the exact zero boundary)."""
    state = _run(TEST_DATA / "invoice_zero_quantity.json", fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "reject"
    assert any(
        f.category == "DATA_INTEGRITY" and "Invalid quantity 0" in f.message
        for f in state.findings
    )
    assert payment.transfer_count == 0


def test_absurdly_large_total_never_auto_approves(fresh_ledger, offline, payment):
    """A ~$1 quadrillion total cannot be backed by any line items the
    inventory could supply, so a MATH_MISMATCH warning is inevitable and
    the >$10k+WARNING rule must escalate -- proving an absurd amount has
    no auto-approve path."""
    state = _run(TEST_DATA / "invoice_huge_total.json", fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "escalate_to_human"
    assert any(f.category == "MATH_MISMATCH" for f in state.findings)
    assert payment.transfer_count == 0


# ---------------------------------------------------------------------------
# 6. Unicode and oversized fields
# ---------------------------------------------------------------------------


def test_unicode_emoji_vendor_survives_end_to_end(fresh_ledger, offline, payment):
    vendor = "Müller & Søn 🚀 Gadgets 株式会社"
    state = _run(TEST_DATA / "invoice_emoji_vendor.json", fresh_ledger, offline, payment)
    assert state.invoice.vendor_parsed == vendor
    assert state.approval_decision.decision == "approve"
    assert payment.processed_keys == {"INV-EMOJI-1"}


def test_extremely_long_fields_do_not_crash_pipeline(tmp_path, fresh_ledger, offline, payment):
    """100k-char vendor and 5k-char invoice number: the pipeline (and the
    sqlite ledger behind it) must complete deterministically, not hang or
    blow up on the oversized strings."""
    doc = {
        "invoice_number": "INV-LONG-" + "X" * 5_000,
        "vendor": {"name": "A" * 100_000},
        "date": "2026-01-20",
        "due_date": "2026-02-20",
        "line_items": [{"item": "WidgetA", "quantity": 1, "unit_price": 250.00, "amount": 250.00}],
        "subtotal": 250.00,
        "total": 250.00,
        "currency": "USD",
    }
    path = tmp_path / "long_fields.json"
    path.write_text(json.dumps(doc))

    state = _run(path, fresh_ledger, offline, payment)
    assert state.approval_decision is not None
    assert state.invoice.vendor_parsed == "A" * 100_000
    # Ledger stayed functional after storing the oversized row.
    assert fresh_ledger.is_duplicate_invoice(doc["invoice_number"]) is True


# ---------------------------------------------------------------------------
# 7. XML with unexpected nesting
# ---------------------------------------------------------------------------


def test_xml_unexpected_nesting_fails_closed(fresh_ledger, offline, payment):
    """Well-formed XML in a completely different schema (no <header>, no
    <line_items>): parses to an empty extraction with notes, and the
    pipeline rejects on DATA_INTEGRITY rather than paying or crashing."""
    path = TEST_DATA / "unexpected_nesting.xml"
    raw = parse_invoice(str(path))
    assert raw.source_format == "xml"
    assert raw.invoice_number is None
    assert any("no <header> element found" in n for n in raw.notes)

    state = _run(path, fresh_ledger, offline, payment)
    assert state.approval_decision.decision == "reject"
    assert any(f.category == "DATA_INTEGRITY" for f in state.findings)
    assert payment.transfer_count == 0
