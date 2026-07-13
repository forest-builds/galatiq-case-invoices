"""XML parser (AD-3). Maps the ``<invoice><header>/<line_items>/<totals>``
shape (invoice_1014) into :class:`RawExtraction`.

invoice_1014 carries an explicit ``<currency>EUR</currency>`` in the header
-- captured into ``RawExtraction.currency``; every other fixture format
defaults to ``"USD"`` (the ``RawExtraction`` field default) since none of
them state a currency at all.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from backend.core.domain import RawExtraction, RawLineItem
from backend.core.errors import InvoiceSourceError
from backend.core.ports import InvoiceSourcePort

from ._normalize import try_parse_number

_TOTALS_TAGS = ("subtotal", "tax_rate", "tax_amount", "shipping", "total")


def _text(el: ET.Element | None) -> str | None:
    if el is None or el.text is None:
        return None
    stripped = el.text.strip()
    return stripped or None


def _numeric_or_raw(token: str, notes: list[str], context: str):
    value = try_parse_number(token)
    if value is None:
        notes.append(f"{context}: could not parse numeric token {token!r}")
        return token.strip()
    return value


class XmlInvoiceParser(InvoiceSourcePort):
    """Parses .xml invoices (AD-3)."""

    def parse(self, path: str) -> RawExtraction:
        try:
            tree = ET.parse(path)
        except OSError as exc:
            raise InvoiceSourceError(f"cannot read XML file {path!r}: {exc}") from exc
        except ET.ParseError as exc:
            raise InvoiceSourceError(
                f"XML file {path!r} is not well-formed: {exc}"
            ) from exc

        root = tree.getroot()
        extraction = RawExtraction()

        header = root.find("header")
        if header is not None:
            extraction.invoice_number = _text(header.find("invoice_number"))
            extraction.vendor = _text(header.find("vendor"))
            extraction.date = _text(header.find("date"))
            extraction.due_date = _text(header.find("due_date"))
            extraction.currency = _text(header.find("currency")) or "USD"
        else:
            extraction.notes.append("no <header> element found")

        line_items_el = root.find("line_items")
        if line_items_el is not None:
            for i, item_el in enumerate(line_items_el.findall("item")):
                name = _text(item_el.find("name"))
                if name is None:
                    extraction.notes.append(
                        f"line_items[{i}]: missing <name>, "
                        f"raw={ET.tostring(item_el, encoding='unicode').strip()!r}"
                    )
                    name = ""
                qty_raw = _text(item_el.find("quantity"))
                price_raw = _text(item_el.find("unit_price"))
                amount_raw = _text(item_el.find("amount"))
                extraction.line_items.append(
                    RawLineItem(
                        raw_name=name,
                        quantity=(
                            _numeric_or_raw(
                                qty_raw, extraction.notes, f"line_item {name!r} quantity"
                            )
                            if qty_raw is not None
                            else None
                        ),
                        unit_price=(
                            _numeric_or_raw(
                                price_raw,
                                extraction.notes,
                                f"line_item {name!r} unit_price",
                            )
                            if price_raw is not None
                            else None
                        ),
                        line_amount=(
                            _numeric_or_raw(
                                amount_raw,
                                extraction.notes,
                                f"line_item {name!r} line_amount",
                            )
                            if amount_raw is not None
                            else None
                        ),
                    )
                )
        else:
            extraction.notes.append("no <line_items> element found")

        totals_el = root.find("totals")
        if totals_el is not None:
            for tag in _TOTALS_TAGS:
                value = _text(totals_el.find(tag))
                if value is not None:
                    extraction.totals[tag] = _numeric_or_raw(
                        value, extraction.notes, f"totals.{tag}"
                    )

        payment_terms = _text(root.find("payment_terms"))
        if payment_terms is not None:
            extraction.totals["payment_terms"] = payment_terms

        extraction.source_path = path
        extraction.source_format = "xml"
        return extraction
