"""Above-and-beyond intake robustness:

1. Empty / no-text-layer PDFs surface SOURCE_UNREADABLE and fail closed.
2. Content sniff wins over a lying extension; unknown types quarantine.
3. XLSX parses into the same RawExtraction shape as CSV.
4. PDF OCR fallback recovers text when the native layer is thin/empty.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from openpyxl import Workbook

from backend.adapters.parsers import parse_invoice
from backend.adapters.parsers._detect import detect_format
from backend.adapters.parsers import pdf as pdf_mod
from backend.adapters.parsers.pdf import OCR_USED_PREFIX, SOURCE_UNREADABLE_NO_TEXT
from backend.adapters.mcp_db import InventoryLedgerMCPClient
from backend.adapters.payment import MockPaymentAdapter
from backend.adapters.reasoning.offline import OfflineReasoningAdapter
from backend.core.agents.ingestion import build_invoice_from_raw
from backend.core.graph import run_invoice
from backend.core.ports import InvoiceSourcePort
from backend.db.seed import seed

INVOICE_DIR = Path("data/invoices")

_SAMPLE_INVOICE_TEXT = """\
INVOICE
Invoice Number: INV-OCR-1
Vendor: Widgets Inc.
Date: 2026-01-15
Due Date: 2026-02-15
WidgetA  2  250.00  500.00
Total: 500.00
"""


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


# ---------------------------------------------------------------------------
# 1. Empty PDF / no text layer
# ---------------------------------------------------------------------------


def _minimal_empty_text_pdf(path: Path) -> None:
    """Write a valid one-page PDF with no content stream text operators.

    pdfplumber can open it, but extract_text() yields empty -- the same
    failure mode as a scanned/image-only invoice without OCR.
    """
    # Minimal PDF 1.4: one empty page, no fonts/text.
    content = b"""%PDF-1.4
1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj
2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj
3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>endobj
4 0 obj<< /Length 0 >>stream
endstream
endobj
xref
0 5
0000000000 65535 f 
0000000009 00000 n 
0000000058 00000 n 
0000000115 00000 n 
0000000206 00000 n 
trailer<< /Size 5 /Root 1 0 R >>
startxref
279
%%EOF
"""
    path.write_bytes(content)


def test_empty_pdf_stamps_source_unreadable(tmp_path, monkeypatch):
    """Blank page: OCR is attempted, yields nothing, then SOURCE_UNREADABLE."""
    pdf_path = tmp_path / "blank.pdf"
    _minimal_empty_text_pdf(pdf_path)

    def _empty_ocr(_path: str):
        return "", [f"{pdf_mod.OCR_FAILED_PREFIX} tesseract returned no text for 1 page(s)"]

    monkeypatch.setattr(pdf_mod, "_ocr_pdf_pages", _empty_ocr)

    raw = parse_invoice(str(pdf_path))
    assert raw.source_format == "pdf"
    assert any(n.startswith("SOURCE_UNREADABLE:") for n in raw.notes)
    assert SOURCE_UNREADABLE_NO_TEXT in raw.notes
    assert raw.line_items == []
    assert raw.vendor is None


def test_empty_pdf_fails_closed_through_pipeline(tmp_path, fresh_ledger, offline, payment, monkeypatch):
    pdf_path = tmp_path / "blank_scan.pdf"
    _minimal_empty_text_pdf(pdf_path)
    monkeypatch.setattr(
        pdf_mod,
        "_ocr_pdf_pages",
        lambda _p: ("", [f"{pdf_mod.OCR_FAILED_PREFIX} empty"]),
    )

    state = run_invoice(str(pdf_path), RoutingSource(), fresh_ledger, offline, offline, payment)
    assert state.approval_decision is not None
    assert state.approval_decision.decision == "reject"
    assert any(f.category == "DATA_INTEGRITY" for f in state.findings)
    assert any(
        "unreadable" in f.message.lower() or "quarantine" in f.message.lower() or "missing" in f.message.lower()
        for f in state.findings
    )


def test_ocr_fallback_recovers_invoice_when_native_text_missing(tmp_path, monkeypatch):
    """No text layer → OCR supplies text → same txt line parser runs."""
    pdf_path = tmp_path / "scan.pdf"
    _minimal_empty_text_pdf(pdf_path)

    def _fake_ocr(_path: str):
        return (
            _SAMPLE_INVOICE_TEXT,
            [f"{OCR_USED_PREFIX} recovered {len(_SAMPLE_INVOICE_TEXT)} chars from 1 page(s) via tesseract (mock)"],
        )

    monkeypatch.setattr(pdf_mod, "_ocr_pdf_pages", _fake_ocr)

    raw = parse_invoice(str(pdf_path))
    assert raw.source_format == "pdf"
    assert raw.invoice_number == "INV-OCR-1"
    assert raw.vendor == "Widgets Inc."
    assert len(raw.line_items) == 1
    assert raw.line_items[0].raw_name == "WidgetA"
    assert any(n.startswith(OCR_USED_PREFIX) for n in raw.notes)
    assert not any(n.startswith("SOURCE_UNREADABLE:") for n in raw.notes)


def test_native_text_pdf_skips_ocr(monkeypatch):
    """Born-digital fixtures must not pay the OCR cost on every parse."""
    called = {"n": 0}

    def _should_not_run(_path: str):
        called["n"] += 1
        return "", ["OCR should not run"]

    monkeypatch.setattr(pdf_mod, "_ocr_pdf_pages", _should_not_run)

    raw = parse_invoice(str(INVOICE_DIR / "invoice_1011.pdf"))
    assert raw.invoice_number == "INV-1011"
    assert called["n"] == 0
    assert not any(n.startswith(OCR_USED_PREFIX) for n in raw.notes)


def _image_only_invoice_pdf(path: Path) -> None:
    """Rasterize invoice text into a PDF with no text operators (scan sim)."""
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (900, 700), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 28)
    except OSError:
        try:
            font = ImageFont.truetype("/Library/Fonts/Arial.ttf", 28)
        except OSError:
            font = ImageFont.load_default()

    y = 40
    for line in _SAMPLE_INVOICE_TEXT.strip().splitlines():
        draw.text((40, y), line, fill="black", font=font)
        y += 40

    # PIL writes an image-only PDF (no extractable text layer).
    img.save(path, "PDF", resolution=150.0)


def test_ocr_end_to_end_image_pdf_when_tesseract_present(tmp_path):
    """Live Tesseract path — skipped if the binary is not installed."""
    ok, detail = pdf_mod._tesseract_available()
    if not ok:
        pytest.skip(f"tesseract not available: {detail}")

    pdf_path = tmp_path / "image_invoice.pdf"
    _image_only_invoice_pdf(pdf_path)

    # Confirm native layer is empty/thin so OCR is the recovery path.
    native, _ = pdf_mod._extract_pdf_text(str(pdf_path))
    assert pdf_mod._native_text_is_thin(native)

    raw = parse_invoice(str(pdf_path))
    assert any(n.startswith(OCR_USED_PREFIX) for n in raw.notes), raw.notes
    # OCR is lossy — require the high-signal fields rather than perfect equality.
    assert raw.invoice_number is not None
    assert "OCR" in (raw.invoice_number or "") or "INV" in (raw.invoice_number or "")
    assert raw.vendor is not None
    assert "Widget" in (raw.vendor or "") or any(
        "Widget" in (li.raw_name or "") for li in raw.line_items
    )


# ---------------------------------------------------------------------------
# 2. MIME / content sniff + quarantine
# ---------------------------------------------------------------------------


def test_content_sniff_detects_pdf_magic():
    path = INVOICE_DIR / "invoice_1011.pdf"
    detected = detect_format(str(path))
    assert detected.format == "pdf"
    assert detected.method == "content"


def test_content_sniff_wins_over_wrong_extension(tmp_path):
    """A real PDF renamed to .txt must still route to the PDF parser."""
    src = INVOICE_DIR / "invoice_1011.pdf"
    disguised = tmp_path / "looks_like_text.txt"
    shutil.copy(src, disguised)

    detected = detect_format(str(disguised))
    assert detected.format == "pdf"
    assert detected.extension_mismatch is True

    raw = parse_invoice(str(disguised))
    assert raw.source_format == "pdf"
    assert raw.invoice_number == "INV-1011"
    assert any(n.startswith("FORMAT_MISMATCH:") for n in raw.notes)


def test_unknown_binary_is_quarantined(tmp_path, fresh_ledger, offline, payment):
    junk = tmp_path / "mystery.bin"
    junk.write_bytes(b"\x00\x01\x02\xffNOT_AN_INVOICE\xde\xad")

    raw = parse_invoice(str(junk))
    assert raw.source_format == "quarantine"
    assert any(n.startswith("QUARANTINE:") for n in raw.notes)

    # Pipeline does not crash; fail closed.
    state = run_invoice(str(junk), RoutingSource(), fresh_ledger, offline, offline, payment)
    assert state.approval_decision is not None
    assert state.approval_decision.decision == "reject"
    assert any(f.category == "DATA_INTEGRITY" for f in state.findings)
    assert any("quarantine" in f.message.lower() for f in state.findings)


def test_extensionless_json_sniffed(tmp_path):
    src = INVOICE_DIR / "invoice_1004.json"
    no_ext = tmp_path / "payload"
    shutil.copy(src, no_ext)

    detected = detect_format(str(no_ext))
    assert detected.format == "json"
    assert detected.method == "content"

    raw = parse_invoice(str(no_ext))
    assert raw.source_format == "json"
    assert raw.invoice_number == "INV-1004"


# ---------------------------------------------------------------------------
# 3. XLSX
# ---------------------------------------------------------------------------


def test_xlsx_fixture_parses_like_csv_1006():
    path = INVOICE_DIR / "invoice_1017.xlsx"
    assert path.exists(), "expected data/invoices/invoice_1017.xlsx fixture"

    raw = parse_invoice(str(path))
    assert raw.source_format == "xlsx"
    assert raw.invoice_number == "INV-1017"
    assert raw.vendor == "Acme Industrial Supplies"
    assert len(raw.line_items) == 2
    assert raw.totals.get("total") == 2750.0 or raw.totals.get("total") == 2750

    invoice = build_invoice_from_raw(raw)
    assert invoice.invoice_number == "INV-1017"
    assert invoice.vendor_parsed == "Acme Industrial Supplies"


def test_xlsx_content_sniff_despite_wrong_extension(tmp_path):
    src = INVOICE_DIR / "invoice_1017.xlsx"
    disguised = tmp_path / "workbook.dat"
    shutil.copy(src, disguised)

    detected = detect_format(str(disguised))
    assert detected.format == "xlsx"
    assert detected.method == "content"

    raw = parse_invoice(str(disguised))
    assert raw.source_format == "xlsx"
    assert raw.invoice_number == "INV-1017"


def test_generate_vertical_xlsx_roundtrip(tmp_path):
    """Programmatic vertical layout (field/value) matches CSV path semantics."""
    path = tmp_path / "vertical.xlsx"
    wb = Workbook()
    ws = wb.active
    rows = [
        ("field", "value"),
        ("invoice_number", "INV-XLSX-1"),
        ("vendor", "Widgets Inc."),
        ("date", "2026-01-15"),
        ("due_date", "2026-02-15"),
        ("item", "WidgetA"),
        ("quantity", "2"),
        ("unit_price", "250.00"),
        ("total", "500.00"),
    ]
    for r in rows:
        ws.append(list(r))
    wb.save(path)

    raw = parse_invoice(str(path))
    assert raw.invoice_number == "INV-XLSX-1"
    assert raw.vendor == "Widgets Inc."
    assert len(raw.line_items) == 1
    assert raw.line_items[0].raw_name == "WidgetA"
