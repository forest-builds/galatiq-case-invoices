"""Golden test matrix. Each entry: filename -> ExpectedOutcome(decision,
must_findings). must_findings are categories that MUST be present in the
result; extra findings beyond that set are allowed (not asserted exact).

Verified empirically against the wired pipeline with a fresh temp DB per
invoice (offline reasoning adapter, deterministic).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ExpectedOutcome:
    decision: str
    must_findings: list[str] = field(default_factory=list)


EXPECTED_OUTCOMES: dict[str, ExpectedOutcome] = {
    "invoice_1001.txt": ExpectedOutcome("approve"),
    "invoice_1002.txt": ExpectedOutcome("reject", ["STOCK_EXCEEDED"]),
    "invoice_1003.txt": ExpectedOutcome("escalate_to_human", ["STOCK_EXCEEDED", "FRAUD_SIGNAL"]),
    "invoice_1004.json": ExpectedOutcome("approve"),
    # invoice_1004_revised.json is asserted separately (test_duplicate_invoice_detected) --
    # it must run AFTER invoice_1004.json on the SAME db to exercise DUPLICATE_INVOICE.
    "invoice_1005.json": ExpectedOutcome("reject", ["STOCK_EXCEEDED"]),
    "invoice_1006.csv": ExpectedOutcome("approve"),
    "invoice_1007.csv": ExpectedOutcome("reject", ["STOCK_EXCEEDED"]),
    "invoice_1008.txt": ExpectedOutcome("reject", ["UNKNOWN_ITEM"]),
    "invoice_1009.json": ExpectedOutcome("reject", ["DATA_INTEGRITY"]),
    "invoice_1010.txt": ExpectedOutcome("approve", ["PRICE_DEVIATION"]),
    "invoice_1011.txt": ExpectedOutcome("approve"),
    "invoice_1011.pdf": ExpectedOutcome("approve"),
    "invoice_1012.txt": ExpectedOutcome("approve"),
    "invoice_1012.pdf": ExpectedOutcome("approve"),
    "invoice_1013.json": ExpectedOutcome("reject", ["STOCK_EXCEEDED"]),
    "invoice_1013.pdf": ExpectedOutcome("reject", ["STOCK_EXCEEDED"]),
    "invoice_1014.xml": ExpectedOutcome("escalate_to_human", ["CURRENCY_MISMATCH"]),
    "invoice_1015.csv": ExpectedOutcome("approve"),
    "invoice_1016.json": ExpectedOutcome("reject", ["UNKNOWN_ITEM"]),
    # Above-and-beyond format: Excel workbook with the same clean content as 1006.
    "invoice_1017.xlsx": ExpectedOutcome("approve"),
}
