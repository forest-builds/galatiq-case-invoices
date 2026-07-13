"""PDF parser (AD-3). Extracts text with pdfplumber, then hands it to
``adapters/parsers/txt.py``'s :func:`parse_text_content` -- the line-parsing
logic (labels, item tables, OCR-digit repair) lives in exactly one place and
is reused rather than duplicated, per the story brief.

Multi-page PDFs have their per-page text joined with blank lines in page
order before parsing, so a table that happens to span a page boundary is
still just "more lines" to the same line parser.

Image-only / scanned PDFs have no usable text layer: ``extract_text()``
returns empty (or near-empty) strings. Those fall through to an OCR path:

  1. Render each page with pypdfium2 (already pulled in via pdfplumber).
  2. Run Tesseract via pytesseract.
  3. Feed the OCR text into the same line parser.

If OCR is unavailable or also yields nothing, we stamp SOURCE_UNREADABLE so
Validation fails closed rather than inventing fields.
"""

from __future__ import annotations

import logging
import os
import shutil

import pdfplumber

from backend.core.domain import RawExtraction
from backend.core.errors import InvoiceSourceError
from backend.core.ports import InvoiceSourcePort

from .txt import parse_text_content

logger = logging.getLogger(__name__)

# Stable prefixes so Validation / ops can key off them.
SOURCE_UNREADABLE_NO_TEXT = (
    "SOURCE_UNREADABLE: PDF has no extractable text layer "
    "(scanned/image-only, empty, or corrupt). Manual OCR or human review required."
)
OCR_USED_PREFIX = "OCR_USED:"
OCR_UNAVAILABLE_PREFIX = "OCR_UNAVAILABLE:"
OCR_FAILED_PREFIX = "OCR_FAILED:"

# Below this many non-whitespace chars after extract_text(), treat the PDF
# as "no usable text layer" and attempt OCR. Born-digital invoices in the
# fixture set are hundreds of chars; scans with a stray footer digit still
# fall under the threshold.
_MIN_NATIVE_TEXT_CHARS = 40

# Render scale for OCR (~200 DPI equivalent; 72 * scale).
_OCR_RENDER_SCALE = 2.5


def _extract_pdf_text(path: str) -> tuple[str, int]:
    """Return (joined_text, page_count) from the native text layer."""
    try:
        with pdfplumber.open(path) as pdf:
            page_count = len(pdf.pages)
            pages_text = [page.extract_text() or "" for page in pdf.pages]
    except OSError as exc:
        raise InvoiceSourceError(f"cannot open PDF {path!r}: {exc}") from exc
    except Exception as exc:  # pdfplumber/pdfminer raise assorted exceptions
        raise InvoiceSourceError(
            f"PDF {path!r} could not be read/decoded: {exc}"
        ) from exc
    return "\n".join(pages_text), page_count


def _tesseract_available() -> tuple[bool, str]:
    """Return (ok, detail). Honors TESSERACT_CMD if set."""
    configured = os.environ.get("TESSERACT_CMD")
    if configured:
        if os.path.isfile(configured) and os.access(configured, os.X_OK):
            return True, configured
        return False, f"TESSERACT_CMD={configured!r} is not an executable file"

    which = shutil.which("tesseract")
    if which:
        return True, which
    return False, "tesseract binary not found on PATH (brew install tesseract)"


def _ocr_pdf_pages(path: str) -> tuple[str, list[str]]:
    """Render PDF pages and OCR them. Returns (joined_text, notes).

    Never raises for soft failures (missing tesseract, empty OCR) -- callers
    decide whether to quarantine. Hard open errors still raise InvoiceSourceError.
    """
    notes: list[str] = []
    ok, detail = _tesseract_available()
    if not ok:
        notes.append(f"{OCR_UNAVAILABLE_PREFIX} {detail}")
        return "", notes

    try:
        import pypdfium2 as pdfium
        import pytesseract
        from PIL import Image
    except ImportError as exc:
        notes.append(f"{OCR_UNAVAILABLE_PREFIX} missing Python package: {exc}")
        return "", notes

    if os.environ.get("TESSERACT_CMD"):
        pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]

    try:
        doc = pdfium.PdfDocument(path)
    except Exception as exc:
        raise InvoiceSourceError(
            f"PDF {path!r} could not be opened for OCR render: {exc}"
        ) from exc

    page_texts: list[str] = []
    try:
        page_count = len(doc)
        for i in range(page_count):
            page = doc[i]
            try:
                bitmap = page.render(scale=_OCR_RENDER_SCALE)
                pil_image: Image.Image = bitmap.to_pil()
            except Exception as exc:
                notes.append(f"{OCR_FAILED_PREFIX} page {i + 1} render failed: {exc}")
                page_texts.append("")
                continue
            try:
                text = pytesseract.image_to_string(pil_image)
            except pytesseract.TesseractNotFoundError:
                notes.append(
                    f"{OCR_UNAVAILABLE_PREFIX} tesseract not found at runtime"
                )
                return "", notes
            except Exception as exc:
                notes.append(f"{OCR_FAILED_PREFIX} page {i + 1} tesseract failed: {exc}")
                page_texts.append("")
                continue
            page_texts.append(text or "")
    finally:
        doc.close()

    joined = "\n".join(page_texts)
    if joined.strip():
        notes.append(
            f"{OCR_USED_PREFIX} recovered {len(joined.strip())} chars from "
            f"{len(page_texts)} page(s) via tesseract ({detail})"
        )
    else:
        notes.append(
            f"{OCR_FAILED_PREFIX} tesseract returned no text for {len(page_texts)} page(s)"
        )
    return joined, notes


def _native_text_is_thin(text: str) -> bool:
    return len(text.strip()) < _MIN_NATIVE_TEXT_CHARS


class PdfInvoiceParser(InvoiceSourcePort):
    """Parses .pdf invoices: native text first, OCR fallback, then quarantine."""

    def parse(self, path: str) -> RawExtraction:
        text, page_count = _extract_pdf_text(path)
        notes: list[str] = []
        used_ocr = False

        if _native_text_is_thin(text):
            logger.info(
                "pdf: thin/empty native text on %s (%d chars, %d pages) -- trying OCR",
                path,
                len(text.strip()),
                page_count,
            )
            notes.append(
                f"native_text_chars={len(text.strip())}; pdf_page_count={page_count}; "
                f"threshold={_MIN_NATIVE_TEXT_CHARS} -- attempting OCR fallback"
            )
            ocr_text, ocr_notes = _ocr_pdf_pages(path)
            notes.extend(ocr_notes)
            if ocr_text.strip():
                text = ocr_text
                used_ocr = True
            else:
                extraction = RawExtraction()
                extraction.notes.extend(notes)
                extraction.notes.append(SOURCE_UNREADABLE_NO_TEXT)
                extraction.source_path = path
                extraction.source_format = "pdf"
                return extraction

        extraction = parse_text_content(text)
        extraction.notes = notes + extraction.notes
        if used_ocr:
            # Keep a short breadcrumb even if parse_text_content notes are empty.
            if not any(n.startswith(OCR_USED_PREFIX) for n in extraction.notes):
                extraction.notes.append(f"{OCR_USED_PREFIX} text layer recovered via OCR")
        extraction.source_path = path
        extraction.source_format = "pdf"
        return extraction
