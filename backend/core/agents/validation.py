"""Validation agent (AD-5, AD-6, AD-13). Entirely deterministic -- every
Finding is produced by a plain function, never LLM judgment.

CATALOG mirrors db/seed.py's inventory seed exactly (item name -> catalog
unit price). Duplicated here as a local constant rather than adding a new
MCP tool beyond AD-4's pinned 5 (+1 read tool) -- see the implementation
report for this documented deviation.
"""

from __future__ import annotations

import logging
import re
from decimal import Decimal, InvalidOperation

from backend.core.agents.ingestion import _looks_repairable
from backend.core.domain import Finding, GraphState, Invoice
from backend.core.ports import InventoryLedgerPort

logger = logging.getLogger(__name__)

CATALOG: dict[str, Decimal] = {
    "WidgetA": Decimal("250.00"),
    "WidgetB": Decimal("500.00"),
    "GadgetX": Decimal("750.00"),
    "FakeItem": Decimal("1000.00"),
}

# Match substring (a stem, so "penalt" catches penalty/penalties) -> the
# word shown to a human, so findings never surface a truncated stem.
_FRAUD_KEYWORDS = {
    "urgent": "urgent",
    "immediately": "immediately",
    "wire transfer": "wire transfer",
    "penalt": "penalty",
}

_MATH_TOLERANCE = Decimal("0.01")
_PRICE_DEVIATION_THRESHOLD = Decimal("0.10")


def _normalize_name(name: str) -> str:
    """Lowercase, strip whitespace/punctuation/parentheticals. 'Widget A'
    and 'WidgetA (rush order)' both normalize to 'widgeta'. No fuzzy-
    distance matching (spine Deferred)."""
    without_parens = re.sub(r"\([^)]*\)", "", name)
    return re.sub(r"[^a-z0-9]", "", without_parens.lower())


_NORMALIZED_CATALOG = {_normalize_name(k): k for k in CATALOG}


def _required_field_repair_targets(invoice: Invoice) -> list[str]:
    """AD-6: loop back to Ingestion only when a required field is
    structurally unparseable AND retrying could plausibly help (the raw
    text contains a digit -- see _looks_repairable)."""
    targets = []
    if invoice.vendor_parsed is None and _looks_repairable(invoice.vendor_raw):
        targets.append("vendor")
    if invoice.due_date_parsed is None and _looks_repairable(invoice.due_date_raw):
        targets.append("due_date")
    return targets


def _source_readability_findings(invoice: Invoice, source_format: str) -> list[Finding]:
    """Fail closed on unreadable / quarantined sources.

    Empty text-layer PDFs and unrecognized payloads are stamped by the
    parser layer with stable note prefixes (SOURCE_UNREADABLE / QUARANTINE).
    We surface those as CRITICAL DATA_INTEGRITY findings so Approval never
    pays a document we could not actually read.
    """
    findings: list[Finding] = []
    notes = invoice.raw_extraction_notes
    if source_format == "quarantine" or any(n.startswith("QUARANTINE:") for n in notes):
        findings.append(
            Finding(
                category="DATA_INTEGRITY",
                severity="CRITICAL",
                message="Source quarantined: unsupported or unrecognized invoice format",
                raw_evidence={
                    "source_format": source_format,
                    "notes": [n for n in notes if n.startswith("QUARANTINE:") or n.startswith("detection_")],
                },
            )
        )
    if any(n.startswith("SOURCE_UNREADABLE:") for n in notes):
        findings.append(
            Finding(
                category="DATA_INTEGRITY",
                severity="CRITICAL",
                message="Source unreadable: no extractable text (scanned/image-only PDF or empty)",
                raw_evidence={
                    "source_format": source_format,
                    "notes": [n for n in notes if n.startswith("SOURCE_UNREADABLE:")],
                },
            )
        )
    return findings


def _data_integrity_findings(invoice: Invoice) -> list[Finding]:
    findings = []
    if not invoice.vendor_parsed:
        findings.append(
            Finding(
                category="DATA_INTEGRITY",
                severity="CRITICAL",
                message="Vendor is missing or empty",
                raw_evidence={"vendor_raw": invoice.vendor_raw},
            )
        )
    if invoice.amount.value <= 0:
        # A zero or negative total must never reach payment: paying a
        # negative amount is an unauthorized refund/credit vector, and a
        # zero total means the total was missing or meaningless. Without
        # this check an otherwise-clean invoice with total=-500.00 sails
        # through the WARNING-only policy branches and gets "paid".
        findings.append(
            Finding(
                category="DATA_INTEGRITY",
                severity="CRITICAL",
                message=f"Invoice total is not a positive amount: {invoice.amount}",
                raw_evidence={"amount": str(invoice.amount.value), "currency": invoice.currency},
            )
        )
    if invoice.due_date_parsed is None:
        findings.append(
            Finding(
                category="DATA_INTEGRITY",
                severity="CRITICAL",
                message=f"Due date could not be resolved: {invoice.due_date_raw!r}",
                raw_evidence={"due_date_raw": invoice.due_date_raw},
            )
        )
    for li in invoice.line_items:
        if li.quantity <= 0:
            findings.append(
                Finding(
                    category="DATA_INTEGRITY",
                    severity="CRITICAL",
                    message=f"Invalid quantity {li.quantity} for {li.raw_name!r}",
                    raw_evidence={"item": li.raw_name, "quantity": li.quantity},
                )
            )
    return findings


def _item_and_stock_findings(invoice: Invoice, ledger: InventoryLedgerPort) -> list[Finding]:
    findings: list[Finding] = []
    aggregated: dict[str, int] = {}

    for li in invoice.line_items:
        if li.quantity <= 0:
            continue  # already flagged as DATA_INTEGRITY
        canonical = _NORMALIZED_CATALOG.get(_normalize_name(li.raw_name))
        if canonical is None:
            findings.append(
                Finding(
                    category="UNKNOWN_ITEM",
                    severity="CRITICAL",
                    message=f"Item {li.raw_name!r} not found in inventory",
                    raw_evidence={"raw_name": li.raw_name},
                )
            )
            continue
        li.matched_item = canonical
        aggregated[canonical] = aggregated.get(canonical, 0) + li.quantity

    for item, qty in aggregated.items():
        result = ledger.check_stock(item, qty)
        if not result.in_stock:
            findings.append(
                Finding(
                    category="STOCK_EXCEEDED",
                    severity="CRITICAL",
                    message=f"{item}: requested {qty}, only {result.available_qty} in stock",
                    raw_evidence={"item": item, "requested": qty, "available": result.available_qty},
                )
            )

    return findings


def _coerce_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    cleaned = str(value).replace("$", "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _math_findings(invoice: Invoice, raw_totals: dict) -> list[Finding]:
    """Compares against subtotal/tax/shipping/total as stated on the
    invoice itself (raw_totals), not against Invoice.amount alone --
    Invoice.amount is the tax-inclusive total, so comparing line-item sums
    directly against it would falsely flag every invoice with tax."""
    findings = []
    for li in invoice.line_items:
        if li.line_amount is None or li.quantity <= 0:
            continue
        expected = Decimal(li.quantity) * li.unit_price.value
        if abs(expected - li.line_amount.value) > _MATH_TOLERANCE:
            findings.append(
                Finding(
                    category="MATH_MISMATCH",
                    severity="WARNING",
                    message=(
                        f"{li.raw_name}: qty {li.quantity} x unit_price "
                        f"{li.unit_price.value} = {expected}, but line states {li.line_amount.value}"
                    ),
                    raw_evidence={
                        "item": li.raw_name,
                        "expected": str(expected),
                        "actual": str(li.line_amount.value),
                    },
                )
            )

    line_sum = sum(
        (li.line_amount.value if li.line_amount else li.unit_price.value * li.quantity)
        for li in invoice.line_items
        if li.quantity > 0
    ) or Decimal("0")

    subtotal = _coerce_decimal(raw_totals.get("subtotal"))
    tax = _coerce_decimal(raw_totals.get("tax")) or _coerce_decimal(raw_totals.get("tax_amount")) or Decimal("0")
    shipping = _coerce_decimal(raw_totals.get("shipping")) or Decimal("0")
    total = _coerce_decimal(raw_totals.get("total"))

    if subtotal is not None and abs(line_sum - subtotal) > _MATH_TOLERANCE:
        findings.append(
            Finding(
                category="MATH_MISMATCH",
                severity="WARNING",
                message=f"Sum of line items ({line_sum}) does not match stated subtotal ({subtotal})",
                raw_evidence={"line_sum": str(line_sum), "stated_subtotal": str(subtotal)},
            )
        )

    if total is not None:
        base = subtotal if subtotal is not None else line_sum
        expected_total = base + tax + shipping
        if abs(expected_total - total) > _MATH_TOLERANCE:
            findings.append(
                Finding(
                    category="MATH_MISMATCH",
                    severity="WARNING",
                    message=(
                        f"subtotal ({base}) + tax ({tax}) + shipping ({shipping}) = "
                        f"{expected_total}, but stated total is {total}"
                    ),
                    raw_evidence={"expected_total": str(expected_total), "stated_total": str(total)},
                )
            )

    return findings


def _currency_findings(invoice: Invoice) -> list[Finding]:
    if invoice.currency and invoice.currency.upper() != "USD":
        return [
            Finding(
                category="CURRENCY_MISMATCH",
                severity="CRITICAL",
                message=f"Invoice currency is {invoice.currency}, not USD -- no conversion is attempted (AD-10)",
                raw_evidence={"currency": invoice.currency},
            )
        ]
    return []


def _fraud_findings(invoice: Invoice) -> list[Finding]:
    findings = []
    blob = " ".join([invoice.vendor_raw, *invoice.raw_extraction_notes]).lower()
    hit_keywords = [label for stem, label in _FRAUD_KEYWORDS.items() if stem in blob]
    if hit_keywords:
        findings.append(
            Finding(
                category="FRAUD_SIGNAL",
                severity="WARNING",
                message=f"Urgency/fraud language detected: {', '.join(hit_keywords)}",
                raw_evidence={"keywords": hit_keywords},
            )
        )
    if invoice.due_date_raw and invoice.due_date_parsed is None and not _looks_repairable(invoice.due_date_raw):
        # Non-empty but unparseable (e.g. "yesterday") is a suspicious
        # relative-date signal; a genuinely EMPTY due date is missing
        # data (DATA_INTEGRITY), not evidence of fraud.
        findings.append(
            Finding(
                category="FRAUD_SIGNAL",
                severity="WARNING",
                message=f"Due date is a non-absolute/relative value: {invoice.due_date_raw!r}",
                raw_evidence={"due_date_raw": invoice.due_date_raw},
            )
        )
    if "fraud" in invoice.vendor_raw.lower():
        findings.append(
            Finding(
                category="FRAUD_SIGNAL",
                severity="WARNING",
                message=f"Vendor name contains 'fraud': {invoice.vendor_raw!r}",
                raw_evidence={"vendor_raw": invoice.vendor_raw},
            )
        )
    return findings


def _price_deviation_findings(invoice: Invoice) -> list[Finding]:
    if invoice.currency.upper() != "USD":
        return []
    findings = []
    for li in invoice.line_items:
        if not li.matched_item:
            continue
        catalog_price = CATALOG.get(li.matched_item)
        if not catalog_price or catalog_price == 0:
            continue
        deviation = abs(li.unit_price.value - catalog_price) / catalog_price
        if deviation > _PRICE_DEVIATION_THRESHOLD:
            findings.append(
                Finding(
                    category="PRICE_DEVIATION",
                    severity="WARNING",
                    message=(
                        f"{li.raw_name}: unit_price {li.unit_price.value} deviates "
                        f"{deviation:.0%} from catalog price {catalog_price}"
                    ),
                    raw_evidence={
                        "item": li.matched_item,
                        "unit_price": str(li.unit_price.value),
                        "catalog_price": str(catalog_price),
                    },
                )
            )
    return findings


def make_validation_node(ledger: InventoryLedgerPort):
    def validation(state: GraphState) -> dict:
        invoice = state.invoice
        assert invoice is not None

        repair_targets = _required_field_repair_targets(invoice)
        if repair_targets and state.ingestion_repair_count < 2:
            logger.info("validation: bouncing to ingestion for repair of %s", repair_targets)
            return {
                "ingestion_repair_count": state.ingestion_repair_count + 1,
                "repair_targets": repair_targets,
                "stage": "ingestion",
            }

        raw = state.raw_extraction
        raw_totals = raw.totals if raw else {}
        source_format = raw.source_format if raw else ""

        findings: list[Finding] = []
        findings.extend(_source_readability_findings(invoice, source_format))
        findings.extend(_data_integrity_findings(invoice))
        findings.extend(_item_and_stock_findings(invoice, ledger))
        findings.extend(_math_findings(invoice, raw_totals))
        findings.extend(_currency_findings(invoice))
        findings.extend(_fraud_findings(invoice))
        findings.extend(_price_deviation_findings(invoice))

        if ledger.is_duplicate_invoice(invoice.invoice_number):
            findings.append(
                Finding(
                    category="DUPLICATE_INVOICE",
                    severity="CRITICAL",
                    message=f"Invoice {invoice.invoice_number} already exists in the ledger",
                    raw_evidence={"invoice_number": invoice.invoice_number},
                )
            )

        logger.info("validation: %d findings for %s", len(findings), invoice.invoice_number)
        # Write-once by Validation (AD-13); also persist the (possibly
        # item-matched) invoice back into state since matched_item was
        # mutated in place above.
        return {"findings": findings, "invoice": invoice, "repair_targets": [], "stage": "approval"}

    return validation
