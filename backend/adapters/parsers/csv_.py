"""CSV parser (AD-3). Handles the two distinct CSV layouts present in the
fixtures:

  (a) Vertical key/value CSV (``field,value`` header, invoice_1006) with
      repeated ``item``/``quantity``/``unit_price`` groups -- a new line
      item starts every time an ``item`` row is seen, and the
      ``quantity``/``unit_price`` rows that follow fill it in.
  (b) Wide, one-row-per-line-item CSV with a real header row
      (invoice_1007, invoice_1015). Some trailing rows have an empty
      "Invoice Number" cell but hold a summary label/value pair in a
      shifted column, e.g. ``,,,,,,Subtotal:,14750.00`` -- those are
      detected (empty Invoice Number + a non-empty label-looking cell) and
      routed into ``totals`` instead of becoming a garbage line item.
"""

from __future__ import annotations

import csv
import re

from backend.core.domain import RawExtraction, RawLineItem
from backend.core.errors import InvoiceSourceError
from backend.core.ports import InvoiceSourcePort

from ._normalize import try_parse_number

_TOTAL_LABEL_KEY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("subtotal", re.compile(r"sub[\s-]*total", re.IGNORECASE)),
    ("shipping", re.compile(r"shipping", re.IGNORECASE)),
    ("tax", re.compile(r"tax", re.IGNORECASE)),
    ("total", re.compile(r"total", re.IGNORECASE)),
    ("payment_terms", re.compile(r"payment\s*terms|terms", re.IGNORECASE)),
]


def _classify_total_label(label: str) -> str:
    """Map a free-text label cell (e.g. 'Tax (6%):') to a canonical
    totals-dict key, falling back to the cleaned label itself if nothing
    recognized matches -- unrecognized labels are still captured, never
    dropped (AD-11)."""
    for key, pattern in _TOTAL_LABEL_KEY_PATTERNS:
        if pattern.search(label):
            return key
    return label.strip(" :").lower() or "note"


def _numeric_or_raw(token: str, notes: list[str], context: str):
    value = try_parse_number(token)
    if value is None:
        notes.append(f"{context}: could not parse numeric token {token!r}")
        return token.strip()
    return value


def _read_rows(path: str) -> list[list[str]]:
    try:
        # utf-8-sig: transparently strips a UTF-8 BOM if present (files
        # exported from Excel/Windows tooling often carry one). With plain
        # "utf-8" the BOM survives into the first header cell, so a vertical
        # "field,value" CSV mis-detects as the wide layout and silently
        # loses every field. For BOM-less files utf-8-sig == utf-8.
        with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
            return list(csv.reader(f))
    except OSError as exc:
        raise InvoiceSourceError(f"cannot read CSV file {path!r}: {exc}") from exc


def _parse_vertical(rows: list[list[str]]) -> RawExtraction:
    """Layout (a): field,value pairs; item/quantity/unit_price repeat."""
    extraction = RawExtraction()
    current_item: RawLineItem | None = None

    for row in rows[1:]:
        if len(row) < 2:
            if row and row[0].strip():
                extraction.notes.append(f"unrecognized vertical CSV row: {row!r}")
            continue
        field = row[0].strip().lower()
        value = row[1].strip()

        if field == "item":
            if current_item is not None:
                extraction.line_items.append(current_item)
            current_item = RawLineItem(raw_name=value)
        elif field == "quantity":
            if current_item is not None:
                current_item.quantity = _numeric_or_raw(
                    value, extraction.notes, f"line_item {current_item.raw_name!r} quantity"
                )
            else:
                extraction.notes.append(
                    f"'quantity' row with no preceding 'item' row: {value!r}"
                )
        elif field == "unit_price":
            if current_item is not None:
                current_item.unit_price = _numeric_or_raw(
                    value,
                    extraction.notes,
                    f"line_item {current_item.raw_name!r} unit_price",
                )
            else:
                extraction.notes.append(
                    f"'unit_price' row with no preceding 'item' row: {value!r}"
                )
        elif field == "invoice_number":
            extraction.invoice_number = value or extraction.invoice_number
        elif field == "vendor":
            extraction.vendor = value or extraction.vendor
        elif field == "date":
            extraction.date = value or extraction.date
        elif field == "due_date":
            extraction.due_date = value or extraction.due_date
        elif field in ("subtotal", "tax", "shipping", "total"):
            extraction.totals[field] = _numeric_or_raw(
                value, extraction.notes, f"totals.{field}"
            )
        elif field == "payment_terms":
            extraction.totals["payment_terms"] = value
        elif field:
            extraction.notes.append(f"unrecognized field {field!r}: {value!r}")

    if current_item is not None:
        extraction.line_items.append(current_item)

    return extraction


def _parse_wide(rows: list[list[str]]) -> RawExtraction:
    """Layout (b): header row + one row per line item, with occasional
    shifted-column summary rows."""
    extraction = RawExtraction()
    header = [h.strip().lower() for h in rows[0]]

    def col(name: str) -> int | None:
        try:
            return header.index(name)
        except ValueError:
            return None

    idx_invoice = col("invoice number")
    idx_vendor = col("vendor")
    idx_date = col("date")
    idx_due_date = col("due date")
    idx_item = col("item")
    idx_qty = col("qty") if col("qty") is not None else col("quantity")
    idx_price = col("unit price")
    idx_amount = col("line total") if col("line total") is not None else col("amount")

    def cell(row: list[str], i: int | None) -> str:
        if i is None or i >= len(row):
            return ""
        return row[i].strip()

    for row in rows[1:]:
        if not any(c.strip() for c in row):
            continue

        invoice_number_cell = cell(row, idx_invoice)
        if invoice_number_cell:
            extraction.invoice_number = extraction.invoice_number or invoice_number_cell
            extraction.vendor = extraction.vendor or cell(row, idx_vendor) or None
            extraction.date = extraction.date or cell(row, idx_date) or None
            extraction.due_date = extraction.due_date or cell(row, idx_due_date) or None

            name = cell(row, idx_item)
            if not name:
                extraction.notes.append(f"line-item row with no Item value: {row!r}")
                continue
            qty_tok = cell(row, idx_qty)
            price_tok = cell(row, idx_price)
            amount_tok = cell(row, idx_amount)
            extraction.line_items.append(
                RawLineItem(
                    raw_name=name,
                    quantity=(
                        _numeric_or_raw(qty_tok, extraction.notes, f"line_item {name!r} quantity")
                        if qty_tok
                        else None
                    ),
                    unit_price=(
                        _numeric_or_raw(
                            price_tok, extraction.notes, f"line_item {name!r} unit_price"
                        )
                        if price_tok
                        else None
                    ),
                    line_amount=(
                        _numeric_or_raw(
                            amount_tok, extraction.notes, f"line_item {name!r} line_amount"
                        )
                        if amount_tok
                        else None
                    ),
                )
            )
            continue

        # Empty Invoice Number: either a genuinely blank row, or a
        # shifted-column summary row like ",,,,,,Subtotal:,14750.00".
        non_empty = [c.strip() for c in row if c.strip()]
        if len(non_empty) >= 2:
            label, value = non_empty[0], non_empty[-1]
            key = _classify_total_label(label)
            if key == "payment_terms":
                extraction.totals[key] = value
            else:
                extraction.totals[key] = _numeric_or_raw(
                    value, extraction.notes, f"totals.{key}"
                )
        elif len(non_empty) == 1:
            extraction.notes.append(f"unrecognized summary row: {row!r}")

    return extraction


class CsvInvoiceParser(InvoiceSourcePort):
    """Parses .csv invoices (AD-3): dispatches between the vertical
    key/value layout and the wide one-row-per-line-item layout."""

    def parse(self, path: str) -> RawExtraction:
        rows = _read_rows(path)
        if not rows:
            raise InvoiceSourceError(f"CSV file {path!r} is empty")

        header = [h.strip().lower() for h in rows[0]]
        if set(header) == {"field", "value"}:
            extraction = _parse_vertical(rows)
        else:
            extraction = _parse_wide(rows)

        extraction.source_path = path
        extraction.source_format = "csv"
        return extraction
