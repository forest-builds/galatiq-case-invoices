"""XLSX parser (above-and-beyond AD-3 format set).

Vendors routinely email Excel workbooks rather than CSV. We accept both
``.xlsx`` and (via detection) macro-enabled ``.xlsm`` packages that use the
same OpenXML workbook layout.

Layouts supported -- deliberately aligned with ``csv_.py`` so the two
tabular adapters stay interchangeable:

  (a) Vertical key/value sheet: header row ``field,value`` (invoice_1006
      shape).
  (b) Wide one-row-per-line-item sheet with a real header row
      (invoice_1007 / invoice_1015 shape), including shifted-column
      summary rows (empty Invoice Number + label/value pair).

Only the first non-empty sheet is parsed (typical single-invoice workbook).
"""

from __future__ import annotations

from backend.core.domain import RawExtraction
from backend.core.errors import InvoiceSourceError
from backend.core.ports import InvoiceSourcePort

from .csv_ import _parse_vertical, _parse_wide


def _sheet_to_rows(path: str) -> list[list[str]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - dependency declared in pyproject
        raise InvoiceSourceError(
            "openpyxl is required to parse .xlsx invoices; install project deps"
        ) from exc

    # Load via BytesIO so content-sniffed paths that aren't named .xlsx/.xlsm
    # (wrong/missing extension) still open -- openpyxl rejects non-Excel
    # extensions when handed a filesystem path string.
    try:
        from io import BytesIO

        with open(path, "rb") as f:
            payload = BytesIO(f.read())
        wb = load_workbook(payload, read_only=True, data_only=True)
    except OSError as exc:
        raise InvoiceSourceError(f"cannot read XLSX file {path!r}: {exc}") from exc
    except Exception as exc:  # openpyxl raises assorted InvalidFileException etc.
        raise InvoiceSourceError(
            f"XLSX file {path!r} could not be opened as a workbook: {exc}"
        ) from exc

    try:
        for sheet in wb.worksheets:
            rows: list[list[str]] = []
            for row in sheet.iter_rows(values_only=True):
                cells = [("" if c is None else str(c).strip()) for c in row]
                if any(cells):
                    rows.append(cells)
            if rows:
                return rows
    finally:
        wb.close()

    raise InvoiceSourceError(f"XLSX file {path!r} has no non-empty sheets")


class XlsxInvoiceParser(InvoiceSourcePort):
    """Parses .xlsx invoices by normalizing cells to the CSV row model."""

    def parse(self, path: str) -> RawExtraction:
        rows = _sheet_to_rows(path)
        header = [h.strip().lower() for h in rows[0]]
        if set(header) == {"field", "value"}:
            extraction = _parse_vertical(rows)
        else:
            extraction = _parse_wide(rows)

        extraction.source_path = path
        extraction.source_format = "xlsx"
        return extraction
