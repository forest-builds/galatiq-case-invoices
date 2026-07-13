"""Line-oriented parser for freeform/semi-structured text invoices (AD-3).

Also the shared engine reused by ``adapters/parsers/pdf.py``: PDF text is
extracted with pdfplumber and fed straight into :func:`parse_text_content`
so the two formats share exactly one line-parsing implementation rather than
duplicating label/item regexes.

Design notes (see fixtures under ``data/invoices/`` for the real shapes this
was built against):

  - Label detection is done per *line*, tolerant of abbreviations (Vendor /
    Vndr / FROM, Invoice Number / Inv # / INV NO, Date / Dt, Due Date / Due
    Dt / DUE, Total / Amt / TOTAL / Grand Total, Payment Terms / Pymnt Terms
    / Terms). A single line may carry more than one label (e.g. a PDF-
    extracted line like ``"Vendor: Atlas Industrial Supply Due:
    2026-03-24"``) -- all labels on a line are found via independent
    ``finditer`` passes, then resolved into a non-overlapping, left-to-right
    sequence so multi-label lines split correctly.
  - Lines that carry at least one recognized label are never also treated as
    item lines (in every fixture the two never co-occur on one line).
  - Item-line detection tries several layouts in priority order: "qty:
    N unit price: $P", "qty N @ $P ea", "xN $P each", then a generic
    tabular fallback (multi-word name + >=2-space columns, then a
    single-token-name + >=1-space fallback -- the latter is what pdfplumber
    -extracted tables collapse to, since it normalizes column gaps to single
    spaces).
  - Item *names* are captured verbatim -- OCR artifacts like "Widget A"
    (spurious space) or a genuine repeat like "WidgetA (rush order)" are
    never rewritten; fuzzy/inventory matching is downstream's job.
  - Numeric tokens (qty/price/amount/totals) get ``$``/``,`` stripped and
    OCR ``O``->``0`` repaired before a parse is attempted; a token that
    still won't parse is kept as the raw string and flagged in ``notes``
    rather than dropped.
  - Email-wrapper noise (``From:``/``To:``/``Subject:`` header lines
    preceding the actual invoice body, per invoice_1008) is not itself a
    recognized field set, so it's inert -- except "From:" is also a valid
    vendor-label spelling (see invoice_1012's "FROM:"), so a "From:" value
    that looks like an email address (contains "@") is deliberately
    *not* taken as the vendor and is flagged in ``notes`` instead.
"""

from __future__ import annotations

import re

from backend.core.domain import RawExtraction, RawLineItem
from backend.core.errors import InvoiceSourceError
from backend.core.ports import InvoiceSourcePort

from ._normalize import fix_ocr_zero, try_parse_number

# A numeric-ish token: digits and OCR-mangled capital-O digits, optionally
# with a leading $ and internal , / . separators (e.g. "$3,500.O0", "2O26").
NUM = r"\$?[0-9O]+(?:[,.][0-9O]+)*"

# --- Header label patterns -------------------------------------------------
# Each pattern is checked independently against every (stripped) line via
# finditer; matches across all fields are then merged and resolved for
# overlap (earliest start wins) so e.g. "Due Date:" is never partially
# re-matched by the plain "Date:" alternative.
_LABEL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "invoice_number",
        re.compile(
            r"invoice\s*number\s*[:#]|inv\s*#\s*:?|inv\s*no\.?\s*:|invoice\s*[:#]",
            re.IGNORECASE,
        ),
    ),
    (
        "due_date",
        re.compile(r"due\s*date\s*:|due\s*dt\s*:|due\s*:", re.IGNORECASE),
    ),
    ("date", re.compile(r"\bdate\s*:|\bdt\s*:", re.IGNORECASE)),
    ("vendor", re.compile(r"vendor\s*:|vndr\s*:|from\s*:", re.IGNORECASE)),
    ("subtotal", re.compile(r"sub[\s-]*total\s*:", re.IGNORECASE)),
    ("shipping", re.compile(r"shipping\s*:", re.IGNORECASE)),
    (
        "tax",
        re.compile(r"sales\s*tax\s*:|tax\s*(?:\([^)]*\))?\s*:", re.IGNORECASE),
    ),
    (
        "total",
        re.compile(
            r"grand\s*total\s*:|total\s*amount\s*:|\btotal\s*:|\bamt\s*:",
            re.IGNORECASE,
        ),
    ),
    (
        "payment_terms",
        re.compile(r"payment\s*terms\s*:|pymnt\s*terms\s*:|terms\s*:", re.IGNORECASE),
    ),
    ("notes", re.compile(r"notes?\s*:", re.IGNORECASE)),
]

# --- Item-line patterns, tried in priority order ---------------------------
_ITEM_PATTERNS = [
    re.compile(
        rf"^(?P<name>\S(?:.*?\S)?)\s+qty:?\s*(?P<qty>{NUM})\s+"
        rf"unit\s*price:?\s*(?P<price>{NUM})\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^(?P<name>\S(?:.*?\S)?)\s+qty:?\s*(?P<qty>{NUM})\s+@\s*(?P<price>{NUM})"
        rf"\s*(?:ea\.?|each)?\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^-?\s*(?P<name>\S(?:.*?\S)?)\s+x(?P<qty>{NUM})\s+(?P<price>{NUM})\s*"
        rf"(?:each|ea\.?)?\s*$",
        re.IGNORECASE,
    ),
    # Generic tabular, multi-word name allowed, requires a >=2-space gutter
    # before the numeric columns (plain-text fixed-width tables).
    re.compile(
        rf"^(?P<name>\S.*?\S|\S)\s{{2,}}(?P<qty>{NUM})\s+(?P<price>{NUM})\s+"
        rf"(?P<amount>{NUM})(?:\s+(?P<note>\S.*\S|\S))?\s*$"
    ),
    # Generic tabular, multi-word name allowed via letter-led word tokens,
    # single-space gutter -- needed because pdfplumber's extract_text()
    # collapses fixed-width column gutters to a single space, so an
    # OCR-spaced name like "Widget A" (invoice_1012) can't be told apart
    # from a numeric column by whitespace-count alone; each name word must
    # instead start with a letter (numeric/$ tokens never do).
    re.compile(
        rf"^(?P<name>[A-Za-z][A-Za-z0-9()\-]*(?:\s+[A-Za-z][A-Za-z0-9()\-]*)*)"
        rf"\s+(?P<qty>{NUM})\s+(?P<price>{NUM})\s+"
        rf"(?P<amount>{NUM})(?:\s+(?P<note>\S.*\S|\S))?\s*$"
    ),
    # Generic tabular fallback, single-token name (any characters), single-
    # space gutter -- last resort for names that don't start with a letter.
    re.compile(
        rf"^(?P<name>\S+)\s+(?P<qty>{NUM})\s+(?P<price>{NUM})\s+"
        rf"(?P<amount>{NUM})(?:\s+(?P<note>\S.*\S|\S))?\s*$"
    ),
]


def _resolve_label_matches(line: str) -> list[tuple[int, int, str]]:
    """Return non-overlapping (start, end, field) label matches on ``line``,
    earliest-start-wins on overlap (see module docstring)."""
    candidates: list[tuple[int, int, str]] = []
    for field, pattern in _LABEL_PATTERNS:
        for m in pattern.finditer(line):
            candidates.append((m.start(), m.end(), field))
    candidates.sort(key=lambda c: (c[0], -(c[1] - c[0])))
    accepted: list[tuple[int, int, str]] = []
    last_end = -1
    for start, end, field in candidates:
        if start >= last_end:
            accepted.append((start, end, field))
            last_end = end
    return accepted


def _numeric_or_raw(
    token: str, notes: list[str], context: str
) -> int | float | str:
    value = try_parse_number(token)
    if value is None:
        notes.append(f"{context}: could not parse numeric token {token!r}")
        return token.strip()
    return value


def parse_text_content(text: str) -> RawExtraction:
    """Parse already-extracted text (from a .txt file or a PDF's
    ``extract_text()``) into a :class:`RawExtraction`. Does not set
    ``source_path``/``source_format`` -- callers fill those in."""
    extraction = RawExtraction()
    lines = text.splitlines()

    # Track which totals-like keys came from a colon-labeled line so we
    # don't overwrite a good value with a blank one.
    label_line_idx: set[int] = set()

    # First pass: header labels (invoice_number/date/due_date/vendor/totals).
    idx = 0
    while idx < len(lines):
        line = lines[idx].strip()
        if not line:
            idx += 1
            continue
        matches = _resolve_label_matches(line)
        if not matches:
            idx += 1
            continue
        label_line_idx.add(idx)
        pending_note_idx: int | None = None
        for i, (start, end, field) in enumerate(matches):
            value_end = matches[i + 1][0] if i + 1 < len(matches) else len(line)
            value = line[end:value_end].strip(" \t-:")
            if not value:
                continue
            if field == "invoice_number":
                if extraction.invoice_number is None:
                    extraction.invoice_number = value
            elif field == "vendor":
                if "@" in value:
                    extraction.notes.append(
                        f"ignored likely-email-header line as vendor candidate: "
                        f"{line!r}"
                    )
                elif extraction.vendor is None:
                    extraction.vendor = value
            elif field == "date":
                extraction.date = fix_ocr_zero(value)
            elif field == "due_date":
                extraction.due_date = fix_ocr_zero(value)
            elif field == "notes":
                extraction.notes.append(value)
                pending_note_idx = len(extraction.notes) - 1
            else:
                # subtotal / shipping / tax / total / payment_terms all
                # land in the flexible `totals` dict, keyed by their
                # canonical field name -- see AD-11 (parsers capture
                # whatever's labeled, they don't force a schema onto it).
                if field == "payment_terms":
                    extraction.totals[field] = value
                else:
                    extraction.totals[field] = _numeric_or_raw(
                        value, extraction.notes, f"totals.{field}"
                    )

        # A "Notes:"/"NOTES:" label absorbs any immediately-following plain
        # continuation lines (wrapped free text, e.g. invoice_1012's 3-line
        # NOTES block) -- stop at the first blank line, the first line that
        # itself carries a recognized label, or the first line that looks
        # like an item row.
        if pending_note_idx is not None:
            j = idx + 1
            while j < len(lines):
                cont = lines[j].strip()
                if not cont:
                    break
                if _resolve_label_matches(cont):
                    break
                if any(p.match(cont) for p in _ITEM_PATTERNS):
                    break
                extraction.notes[pending_note_idx] = (
                    f"{extraction.notes[pending_note_idx]} {cont}"
                )
                label_line_idx.add(j)
                j += 1
            idx = j
            continue
        idx += 1

    # Second pass: item lines -- any line NOT already consumed by a label.
    for idx, raw_line in enumerate(lines):
        if idx in label_line_idx:
            continue
        line = raw_line.strip()
        if not line:
            continue
        for pattern in _ITEM_PATTERNS:
            m = pattern.match(line)
            if not m:
                continue
            groups = m.groupdict()
            name = groups["name"].strip()
            qty_val = _numeric_or_raw(
                groups["qty"], extraction.notes, f"line_item {name!r} quantity"
            )
            price_val = _numeric_or_raw(
                groups["price"], extraction.notes, f"line_item {name!r} unit_price"
            )
            amount_raw = groups.get("amount")
            amount_val = (
                _numeric_or_raw(
                    amount_raw, extraction.notes, f"line_item {name!r} line_amount"
                )
                if amount_raw
                else None
            )
            extraction.line_items.append(
                RawLineItem(
                    raw_name=name,
                    quantity=qty_val,
                    unit_price=price_val,
                    line_amount=amount_val,
                )
            )
            note = groups.get("note")
            if note:
                extraction.notes.append(
                    f"line_items[{len(extraction.line_items) - 1}] "
                    f"({name!r}): {note.strip()}"
                )
            break

    return extraction


def _read_text_file(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as exc:
        raise InvoiceSourceError(f"cannot read text file {path!r}: {exc}") from exc


class TxtInvoiceParser(InvoiceSourcePort):
    """Parses .txt invoices (AD-3)."""

    def parse(self, path: str) -> RawExtraction:
        text = _read_text_file(path)
        extraction = parse_text_content(text)
        extraction.source_path = path
        extraction.source_format = "txt"
        return extraction
