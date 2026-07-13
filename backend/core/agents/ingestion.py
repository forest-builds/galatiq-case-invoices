"""Ingestion agent (AD-3, AD-6, AD-11, AD-16).

Calls the deterministic InvoiceSourcePort to get a RawExtraction, then maps
it into a complete Invoice -- never drops, guesses, or rejects a field.
On a repair round (Validation bounced back naming specific fields), applies
a small set of additional targeted parsing strategies to just those fields.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from backend.core.domain import Amount, GraphState, Invoice, LineItem, RawExtraction
from backend.core.errors import ReasoningError
from backend.core.ports import InvoiceSourcePort, ReasoningPort

logger = logging.getLogger(__name__)

_DATE_FORMATS = [
    "%Y-%m-%d",
    "%B %d, %Y",
    "%m/%d/%Y",
    "%d-%b-%Y",
    "%b %d %Y",
    "%Y/%m/%d",
]


def _fix_ocr_zero(text: str) -> str:
    """Repair a capital letter O standing in for digit 0 inside a
    digit-adjacent token (e.g. '2O26' -> '2026')."""
    return re.sub(r"(?<=\d)O(?=\d)|(?<=\d)O\b|\bO(?=\d)", "0", text)


def parse_date(raw: str | None) -> date | None:
    """Best-effort date parsing. Returns None (not an exception, not a
    guess) when the raw text isn't a resolvable absolute date -- e.g. the
    literal string 'yesterday' is correctly unparseable, not a bug."""
    if not raw:
        return None
    cleaned = _fix_ocr_zero(raw.strip())
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


def _looks_repairable(raw: str | None) -> bool:
    """A raw value is worth a second parsing attempt only if it contains a
    digit -- i.e. it plausibly IS a date/number our parser mis-formatted,
    as opposed to text like 'yesterday' that no amount of retrying can
    turn into an absolute date."""
    return bool(raw) and any(ch.isdigit() for ch in raw)


def _parse_quantity(raw: object) -> int:
    if raw is None:
        return 0
    if isinstance(raw, int):
        return raw
    try:
        return int(float(str(raw).replace(",", "").strip()))
    except (ValueError, TypeError):
        return 0


def _parse_decimal(raw: object) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float, Decimal)):
        return Decimal(str(raw))
    cleaned = _fix_ocr_zero(str(raw)).replace("$", "").replace(",", "").strip()
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def build_invoice_from_raw(raw: RawExtraction) -> Invoice:
    """AD-11: always produces a complete Invoice, plus raw_extraction_notes
    for anything ambiguous. Never raises on messy data. Deterministic-only
    -- the repair-round LLM verification pass (make_ingestion_node) is
    applied to the result of this function, not inside it."""
    notes = list(raw.notes)

    vendor_raw = raw.vendor or ""
    vendor_parsed: str | None = vendor_raw.strip() or None
    if not vendor_parsed:
        notes.append("vendor could not be determined from source")

    due_date_raw = raw.due_date or ""
    due_date_parsed = parse_date(due_date_raw)
    if due_date_raw and due_date_parsed is None:
        notes.append(f"due_date {due_date_raw!r} did not resolve to an absolute date")

    line_items: list[LineItem] = []
    for item in raw.line_items:
        qty = _parse_quantity(item.quantity)
        unit_price_val = _parse_decimal(item.unit_price) or Decimal("0")
        line_amount_val = _parse_decimal(item.line_amount)
        line_items.append(
            LineItem(
                raw_name=item.raw_name,
                matched_item=None,
                quantity=qty,
                unit_price=Amount(value=unit_price_val, currency=raw.currency),
                line_amount=(
                    Amount(value=line_amount_val, currency=raw.currency)
                    if line_amount_val is not None
                    else None
                ),
            )
        )

    total_val = _parse_decimal(raw.totals.get("total")) or Decimal("0")
    invoice_number = raw.invoice_number or f"UNKNOWN-{abs(hash(raw.source_path)) % 100000}"
    if not raw.invoice_number:
        notes.append("invoice_number missing from source, synthesized a placeholder")

    return Invoice(
        invoice_number=invoice_number,
        vendor_raw=vendor_raw,
        vendor_parsed=vendor_parsed,
        amount=Amount(value=total_val, currency=raw.currency),
        due_date_raw=due_date_raw,
        due_date_parsed=due_date_parsed,
        currency=raw.currency,
        line_items=line_items,
        raw_extraction_notes=notes,
    )


def _apply_field_verification(
    invoice: Invoice,
    repair_targets: list[str],
    reasoning: ReasoningPort,
    offline: ReasoningPort,
) -> None:
    """AD-3's 'agent verification' step, mutating invoice in place. Only
    called on a repair round, and only for the specific field(s) Validation
    named (AD-16) -- never a blind full re-parse. Falls back from the
    online adapter to the offline one on ReasoningError, same pattern as
    Approval/QA (core/agents/approval.py, core/agents/qa_critic.py)."""
    context = {
        "vendor": invoice.vendor_parsed or invoice.vendor_raw,
        "amount": str(invoice.amount),
        "line_items": [li.raw_name for li in invoice.line_items],
    }

    for field in repair_targets:
        raw_value = invoice.vendor_raw if field == "vendor" else invoice.due_date_raw
        try:
            resolved = reasoning.verify_field(field, raw_value, context)
        except ReasoningError as exc:
            logger.warning("ingestion: online verify_field(%s) failed (%s), falling back to offline", field, exc)
            resolved = offline.verify_field(field, raw_value, context)

        if resolved is None:
            invoice.raw_extraction_notes.append(f"repair attempt on {field!r} did not resolve it")
            continue

        if field == "vendor":
            invoice.vendor_parsed = resolved
            invoice.raw_extraction_notes.append(f"vendor resolved via repair pass: {resolved!r}")
        elif field == "due_date":
            resolved_date = parse_date(resolved)
            if resolved_date is not None:
                invoice.due_date_parsed = resolved_date
                invoice.raw_extraction_notes.append(f"due_date resolved via repair pass: {resolved_date.isoformat()}")
            else:
                invoice.raw_extraction_notes.append(
                    f"repair pass returned {resolved!r} for due_date, still not a valid date"
                )


def make_ingestion_node(source_port: InvoiceSourcePort, reasoning: ReasoningPort, offline: ReasoningPort):
    def ingestion(state: GraphState) -> dict:
        logger.info("ingestion: parsing %s (repair_round=%s)", state.source_path, state.ingestion_repair_count)
        raw = source_port.parse(state.source_path)
        invoice = build_invoice_from_raw(raw)

        if state.repair_targets:
            logger.info("ingestion: repair round, verifying fields %s", state.repair_targets)
            _apply_field_verification(invoice, state.repair_targets, reasoning, offline)

        logger.info(
            "ingestion: invoice_number=%s vendor=%s line_items=%d",
            invoice.invoice_number,
            invoice.vendor_parsed,
            len(invoice.line_items),
        )
        return {"invoice": invoice, "raw_extraction": raw, "repair_targets": [], "stage": "validation"}

    return ingestion
