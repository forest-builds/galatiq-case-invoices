"""
Optional utility to generate PDF invoice samples.

Requires: pip install fpdf2

Usage: python data/generate_pdfs.py

The canonical fixture PDFs are written to data/invoices. Extra manual-upload
edge cases are written to data/generated_invoices with a small manifest.
"""

import os
import sys
from pathlib import Path

try:
    from fpdf import FPDF, XPos, YPos
except ImportError:
    print("fpdf2 is required to generate PDFs: pip install fpdf2")
    sys.exit(1)

DATA_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = str(DATA_DIR / "invoices")
GENERATED_OUTPUT_DIR = DATA_DIR / "generated_invoices"


def _money(value):
    return f"${value:,.2f}"


def _text_pdf(path: Path, lines: list[str], title: str | None = None) -> None:
    """Write a born-digital text PDF that exercises the normal PDF parser."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    if title:
        pdf.set_font("Helvetica", "B", 15)
        pdf.cell(0, 9, title, new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
        pdf.ln(2)
    pdf.set_font("Courier", "", 10)
    for line in lines:
        pdf.cell(0, 5.5, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.output(str(path))


def _table_lines(
    *,
    invoice_number: str,
    vendor: str | None,
    date: str,
    due_date: str,
    items: list[tuple[str, int | str, float | str, float | str]],
    subtotal: float | str | None = None,
    tax: float | str = 0,
    shipping: float | str = 0,
    total: float | str | None = None,
    notes: list[str] | None = None,
) -> list[str]:
    line_sum = 0.0
    for _, qty, price, amount in items:
        try:
            line_sum += float(str(amount).replace("$", "").replace(",", ""))
        except ValueError:
            pass
    if subtotal is None:
        subtotal = line_sum
    if total is None:
        total = float(subtotal) + float(tax) + float(shipping)

    lines = [
        "INVOICE",
        f"Invoice Number: {invoice_number}",
    ]
    if vendor is not None:
        lines.append(f"Vendor: {vendor}")
    lines.extend(
        [
            f"Date: {date}",
            f"Due Date: {due_date}",
            "",
            "Item                      Qty      Unit Price      Amount",
            "----------------------------------------------------------",
        ]
    )
    for name, qty, price, amount in items:
        price_s = _money(price) if isinstance(price, (int, float)) else str(price)
        amount_s = _money(amount) if isinstance(amount, (int, float)) else str(amount)
        lines.append(f"{name:<24}  {qty:>3}      {price_s:>10}  {amount_s:>10}")
    lines.extend(
        [
            "----------------------------------------------------------",
            f"Subtotal: {(_money(subtotal) if isinstance(subtotal, (int, float)) else subtotal)}",
            f"Tax: {(_money(tax) if isinstance(tax, (int, float)) else tax)}",
            f"Shipping: {(_money(shipping) if isinstance(shipping, (int, float)) else shipping)}",
            f"Total: {(_money(total) if isinstance(total, (int, float)) else total)}",
        ]
    )
    if notes:
        lines.append("")
        lines.append(f"Notes: {notes[0]}")
        lines.extend(notes[1:])
    return lines


def _image_only_scan(path: Path) -> bool:
    """Create an image-only PDF. Returns False if Pillow is unavailable."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return False

    lines = _table_lines(
        invoice_number="INV-EDGE-2013",
        vendor="Scanned Dock Supplier",
        date="2026-02-14",
        due_date="2026-03-14",
        items=[("WidgetA", 2, 250.00, 500.00), ("WidgetB", 1, 500.00, 500.00)],
        total=1000.00,
        notes=["Image-only scan: should require OCR or fail closed if OCR is unavailable."],
    )
    img = Image.new("RGB", (1300, 1700), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    y = 80
    for line in lines:
        draw.text((80, y), line, fill="black", font=font)
        y += 48
    img.save(path, "PDF", resolution=160.0)
    return True


def create_clean_invoice():
    """INV-1011: Clean, well-structured invoice."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "INVOICE", new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
    pdf.ln(5)

    pdf.set_font("Helvetica", "", 11)
    for label, value in [
        ("Invoice Number:", "INV-1011"),
        ("Vendor:", "Summit Manufacturing Co."),
        ("Date:", "2026-01-20"),
        ("Due Date:", "2026-02-20"),
    ]:
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(45, 7, label)
        pdf.set_font("Helvetica", "", 11)
        pdf.cell(0, 7, value, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(5)
    pdf.set_font("Helvetica", "B", 11)
    for header, w in [("Item", 80), ("Qty", 25), ("Unit Price", 35), ("Amount", 35)]:
        align = "C" if header == "Qty" else ("R" if header != "Item" else "L")
        pdf.cell(w, 8, header, border=1, align=align)
    pdf.ln()

    pdf.set_font("Helvetica", "", 11)
    items = [("WidgetA", 6, 250.00), ("WidgetB", 3, 500.00)]
    subtotal = 0
    for item, qty, price in items:
        amount = qty * price
        subtotal += amount
        pdf.cell(80, 7, item, border=1)
        pdf.cell(25, 7, str(qty), border=1, align="C")
        pdf.cell(35, 7, f"${price:,.2f}", border=1, align="R")
        pdf.cell(35, 7, f"${amount:,.2f}", border=1, align="R")
        pdf.ln()

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(140, 7, "Total:", align="R")
    pdf.cell(35, 7, f"${subtotal:,.2f}", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.output(os.path.join(OUTPUT_DIR, "invoice_1011.pdf"))
    print("  Created invoice_1011.pdf")


def create_messy_invoice():
    """INV-1012: Scanned-style messy invoice with OCR-like artifacts."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Courier", "", 12)

    lines = [
        "                    I N V O I C E",
        "",
        "  FROM:  QuickShip Distributers",
        "         (formerly FastShip Ltd.)",
        "",
        "  INV NO:    INV 1012",
        "  DATE:      26-Jan-2O26",
        "  DUE:       25-Feb-2026",
        "",
        "  TO:    ACME Corp",
        "         Attn: Accounts Payble",
        "",
        "  ----------------------------------------",
        "  ITEM          QTY    PRICE     TOTAL",
        "  ----------------------------------------",
        "  Widget A       12    $250     $3,000.00",
        "  WidgetB         7    $500     $3,500.O0",
        "  Gadget X        4    $750     $3,000.00",
        "  ----------------------------------------",
        "                  SUBTOTAL:     $9,500.00",
        "                  TAX (5%):       $475.00",
        "                  TOTAL:        $9,975.00",
        "",
        "  NOTES: Ref PO-20260115. Deliver to",
        "         warehouse dock B. Contact Jim",
        "         at ext 4421 with questions.",
        "",
        "  Terms: Net 30",
    ]

    for line in lines:
        pdf.cell(0, 6, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.output(os.path.join(OUTPUT_DIR, "invoice_1012.pdf"))
    print("  Created invoice_1012.pdf")


def create_bulk_invoice():
    """INV-1013: Large multi-line-item invoice."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 10, "Bulk Order Invoice", new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="C")
    pdf.ln(3)

    pdf.set_font("Helvetica", "", 10)
    for line in [
        "Invoice: INV-1013                              Date: 2026-01-24",
        "Vendor: Atlas Industrial Supply                 Due:  2026-03-24",
        "Terms: Net 60",
    ]:
        pdf.cell(0, 6, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 10)
    for header, w in [("Item", 60), ("Qty", 20), ("Unit Price", 30), ("Amount", 30), ("Notes", 40)]:
        pdf.cell(w, 7, header, border=1)
    pdf.ln()

    pdf.set_font("Helvetica", "", 10)
    bulk_items = [
        ("WidgetA", 15, 250.00, ""),
        ("WidgetB", 10, 500.00, ""),
        ("GadgetX", 5, 750.00, ""),
        ("WidgetA", 5, 240.00, "Volume discount"),
        ("WidgetB", 8, 480.00, "Volume discount"),
        ("GadgetX", 3, 750.00, "Expedited"),
        ("WidgetA", 2, 250.00, "Replacement"),
        ("GadgetX", 1, 750.00, "Sample"),
    ]

    running_total = 0
    for item, qty, price, note in bulk_items:
        amount = qty * price
        running_total += amount
        pdf.cell(60, 6, item, border=1)
        pdf.cell(20, 6, str(qty), border=1, align="C")
        pdf.cell(30, 6, f"${price:,.2f}", border=1, align="R")
        pdf.cell(30, 6, f"${amount:,.2f}", border=1, align="R")
        pdf.cell(40, 6, note, border=1)
        pdf.ln()

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 10)
    tax = running_total * 0.07
    grand_total = running_total + tax
    pdf.cell(110, 7, "Subtotal:", align="R")
    pdf.cell(30, 7, f"${running_total:,.2f}", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(110, 7, "Tax (7%):", align="R")
    pdf.cell(30, 7, f"${tax:,.2f}", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(110, 7, "Grand Total:", align="R")
    pdf.cell(30, 7, f"${grand_total + 50:,.2f}", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.output(os.path.join(OUTPUT_DIR, "invoice_1013.pdf"))
    print("  Created invoice_1013.pdf")


def create_edge_case_invoices():
    """Generate manual-upload PDFs that exercise parser/policy edges."""
    GENERATED_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cases = [
        {
            "file": "invoice_edge_2001_clean_approval.pdf",
            "expected": "approve",
            "signal": "Clean known items, in stock, matching math.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2001",
                vendor="Summit Manufacturing Co.",
                date="2026-02-01",
                due_date="2026-03-03",
                items=[("WidgetA", 2, 250.00, 500.00), ("WidgetB", 1, 500.00, 500.00)],
                total=1000.00,
            ),
        },
        {
            "file": "invoice_edge_2002_duplicate_a.pdf",
            "expected": "approve first, then duplicate trigger when paired with 2003",
            "signal": "First copy of a duplicated invoice number.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-DUP",
                vendor="Duplicate Test Vendor",
                date="2026-02-02",
                due_date="2026-03-04",
                items=[("WidgetA", 1, 250.00, 250.00)],
                total=250.00,
            ),
        },
        {
            "file": "invoice_edge_2003_duplicate_b.pdf",
            "expected": "escalate_to_human if run after 2002 on the same ledger",
            "signal": "Same invoice number as 2002, different source file.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-DUP",
                vendor="Duplicate Test Vendor",
                date="2026-02-03",
                due_date="2026-03-05",
                items=[("WidgetA", 1, 250.00, 250.00)],
                total=250.00,
            ),
        },
        {
            "file": "invoice_edge_2004_stock_exceeded.pdf",
            "expected": "reject",
            "signal": "Requests more WidgetA than seeded inventory.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2004",
                vendor="Bulk Pressure Supply",
                date="2026-02-04",
                due_date="2026-03-06",
                items=[("WidgetA", 99, 250.00, 24750.00)],
                total=24750.00,
            ),
        },
        {
            "file": "invoice_edge_2005_unknown_item.pdf",
            "expected": "reject",
            "signal": "Unknown catalog item should fail closed.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2005",
                vendor="Unknown Parts LLC",
                date="2026-02-05",
                due_date="2026-03-07",
                items=[("MysteryPart", 1, 100.00, 100.00)],
                total=100.00,
            ),
        },
        {
            "file": "invoice_edge_2006_math_warning_small.pdf",
            "expected": "approve with MATH_MISMATCH warning",
            "signal": "Line math and total math mismatch below the large-invoice threshold.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2006",
                vendor="Arithmetic Drift Co.",
                date="2026-02-06",
                due_date="2026-03-08",
                items=[("WidgetA", 2, 250.00, 400.00)],
                subtotal=400.00,
                total=400.00,
            ),
        },
        {
            "file": "invoice_edge_2007_large_price_warning.pdf",
            "expected": "escalate_to_human",
            "signal": "Large invoice over $10,000 with warning-level price deviation.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2007",
                vendor="Premium Widget Broker",
                date="2026-02-07",
                due_date="2026-03-09",
                items=[("WidgetA", 2, 6000.00, 12000.00)],
                total=12000.00,
            ),
        },
        {
            "file": "invoice_edge_2008_fraud_language.pdf",
            "expected": "escalate_to_human",
            "signal": "Urgency, wire-transfer language, and non-absolute due date.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2008",
                vendor="Urgent Wire Transfer Holdings",
                date="2026-02-08",
                due_date="yesterday",
                items=[("WidgetB", 1, 500.00, 500.00)],
                total=500.00,
                notes=[
                    "Please wire transfer immediately to avoid penalties.",
                    "Do not delay this payment.",
                ],
            ),
        },
        {
            "file": "invoice_edge_2009_zero_total.pdf",
            "expected": "reject",
            "signal": "Zero total must not reach payment.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2009",
                vendor="Zero Total Supply",
                date="2026-02-09",
                due_date="2026-03-11",
                items=[("WidgetA", 1, 250.00, 250.00)],
                subtotal=250.00,
                total=0.00,
            ),
        },
        {
            "file": "invoice_edge_2010_malformed_due_date.pdf",
            "expected": "reject",
            "signal": "Digit-bearing but impossible date should remain unresolved after repair.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2010",
                vendor="Calendar Error Inc.",
                date="2026-02-10",
                due_date="02-31-2026",
                items=[("WidgetA", 1, 250.00, 250.00)],
                total=250.00,
            ),
        },
        {
            "file": "invoice_edge_2011_missing_vendor.pdf",
            "expected": "reject",
            "signal": "Missing vendor line should be DATA_INTEGRITY.",
            "lines": _table_lines(
                invoice_number="INV-EDGE-2011",
                vendor=None,
                date="2026-02-11",
                due_date="2026-03-13",
                items=[("WidgetA", 1, 250.00, 250.00)],
                total=250.00,
            ),
        },
        {
            "file": "invoice_edge_2012_ocr_artifacts.pdf",
            "expected": "approve",
            "signal": "OCR-like zeros and spaced item names should normalize cleanly.",
            "lines": [
                "                    I N V O I C E",
                "",
                "FROM:  QuickShip Distributers",
                "INV NO: INV EDGE 2012",
                "DATE:  26-Jan-2O26",
                "DUE:   25-Feb-2026",
                "",
                "ITEM             QTY    PRICE       TOTAL",
                "Widget A          2     $250.O0     $500.O0",
                "WidgetB           1     $500.00     $500.00",
                "",
                "SUBTOTAL: $1,000.O0",
                "TAX: $0.00",
                "TOTAL: $1,000.O0",
            ],
        },
    ]

    print("Generating manual-upload edge-case PDFs...")
    for case in cases:
        _text_pdf(GENERATED_OUTPUT_DIR / case["file"], case["lines"], title="INVOICE")
        print(f"  Created {case['file']}")

    image_case = {
        "file": "invoice_edge_2013_image_only_scan.pdf",
        "expected": "approve if OCR is available and accurate; reject/fail closed if OCR is unavailable",
        "signal": "Image-only scanned PDF with no native text layer.",
    }
    if _image_only_scan(GENERATED_OUTPUT_DIR / image_case["file"]):
        cases.append(image_case)
        print(f"  Created {image_case['file']}")
    else:
        print("  Skipped invoice_edge_2013_image_only_scan.pdf (Pillow not installed)")

    manifest = [
        "# Generated invoice edge cases",
        "",
        "Manual-upload PDFs produced by `python data/generate_pdfs.py`.",
        "",
        "| File | Expected | Signal |",
        "|------|----------|--------|",
    ]
    for case in cases:
        manifest.append(f"| `{case['file']}` | {case['expected']} | {case['signal']} |")
    manifest.extend(
        [
            "",
            "Notes:",
            "- Run duplicate files 2002 then 2003 on the same ledger to trigger `DUPLICATE_INVOICE`.",
            "- The image-only scan depends on local OCR support; fail-closed rejection is acceptable when OCR is unavailable.",
        ]
    )
    (GENERATED_OUTPUT_DIR / "MANIFEST.md").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    print("  Wrote MANIFEST.md")


if __name__ == "__main__":
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    print("Generating canonical PDF invoices...")
    create_clean_invoice()
    create_messy_invoice()
    create_bulk_invoice()
    create_edge_case_invoices()
    print("Done.")
