"""JSON parser (AD-3). Maps the nested ``vendor``/``line_items`` JSON shape
used by every JSON fixture (invoice_1004, 1004_revised, 1005, 1009, 1013,
1016) straight into :class:`RawExtraction`.

Values come from ``json.loads`` already typed (str/int/float/None), so no
token cleanup (no ``$``/``,`` stripping, no OCR-digit repair) is needed here
-- that machinery is for text-derived formats only. Nulls/empties pass
through as-is rather than being defaulted or rejected (invoice_1009 has
``vendor.name == ""``, ``vendor.address is None``, ``due_date is None``, and
a negative ``quantity: -5`` -- all kept verbatim; validating "is -5 a sane
quantity" is Validation's job, not this parser's, per AD-11).
"""

from __future__ import annotations

import json

from backend.core.domain import RawExtraction, RawLineItem
from backend.core.errors import InvoiceSourceError
from backend.core.ports import InvoiceSourcePort

_TOTALS_KEYS = ("subtotal", "tax_rate", "tax_amount", "shipping", "total")


class JsonInvoiceParser(InvoiceSourcePort):
    """Parses .json invoices (AD-3)."""

    def parse(self, path: str) -> RawExtraction:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except OSError as exc:
            raise InvoiceSourceError(f"cannot read JSON file {path!r}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise InvoiceSourceError(
                f"JSON file {path!r} is not valid JSON: {exc}"
            ) from exc

        if not isinstance(data, dict):
            raise InvoiceSourceError(
                f"JSON file {path!r} does not contain a top-level object"
            )

        extraction = RawExtraction()

        invoice_number = data.get("invoice_number")
        extraction.invoice_number = (
            str(invoice_number) if invoice_number is not None else None
        )

        vendor = data.get("vendor")
        if isinstance(vendor, dict):
            # Pass the name through as-is, including "" (invoice_1009) --
            # an empty string is not the same as "missing" and must not be
            # silently coerced to None here.
            extraction.vendor = vendor.get("name")
        elif isinstance(vendor, str):
            extraction.vendor = vendor
        elif vendor is not None:
            extraction.notes.append(f"unrecognized 'vendor' shape: {vendor!r}")

        extraction.date = data.get("date")
        extraction.due_date = data.get("due_date")
        extraction.currency = data.get("currency") or "USD"

        line_items = data.get("line_items")
        if isinstance(line_items, list):
            for i, item in enumerate(line_items):
                if not isinstance(item, dict):
                    extraction.notes.append(
                        f"line_items[{i}]: unrecognized shape {item!r}"
                    )
                    continue
                name = item.get("item")
                if name is None:
                    extraction.notes.append(
                        f"line_items[{i}]: missing 'item' name, raw={item!r}"
                    )
                    name = ""
                extraction.line_items.append(
                    RawLineItem(
                        raw_name=name,
                        quantity=item.get("quantity"),
                        unit_price=item.get("unit_price"),
                        line_amount=item.get("amount"),
                    )
                )
                note = item.get("note")
                if note:
                    extraction.notes.append(
                        f"line_items[{i}] ({name!r}): {note}"
                    )
        elif line_items is not None:
            extraction.notes.append(f"unrecognized 'line_items' shape: {line_items!r}")

        for key in _TOTALS_KEYS:
            if key in data:
                extraction.totals[key] = data[key]

        payment_terms = data.get("payment_terms")
        if payment_terms is not None:
            extraction.totals["payment_terms"] = payment_terms

        top_level_notes = data.get("notes")
        if isinstance(top_level_notes, str) and top_level_notes:
            extraction.notes.append(top_level_notes)
        elif isinstance(top_level_notes, list):
            extraction.notes.extend(str(n) for n in top_level_notes)

        revision = data.get("revision")
        if revision is not None:
            extraction.notes.append(f"revision: {revision}")

        extraction.source_path = path
        extraction.source_format = "json"
        return extraction
