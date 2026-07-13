"""Service layer for the web driving adapter.

Reuses the exact wiring main.py uses -- same adapters, same ports, same
compiled LangGraph -- and adds only web-shaped concerns on top: a
per-agent trace captured from LangGraph's update stream, JSON-safe
serialization, and dict-shaped results for the API layer.

Nothing here duplicates core logic. The one deliberate mirror is
`resolve()`, which replays the CLI's `main._resolve` orchestration
step-for-step (get record -> preserve pre-resolution state -> record
decision -> pay/finalize on approve) because that flow renders to the
console in main.py and to JSON here; keep the two in sync if either
changes.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from adapters.mcp_db import InventoryLedgerMCPClient
from adapters.payment import MockPaymentAdapter
from adapters.reasoning import get_reasoning_port
from adapters.reasoning.offline import OfflineReasoningAdapter
from core.analysis import build_escalation_report
from core.domain import Decision, GraphState, Invoice
from core.errors import PortError
from core.graph import build_graph

# Deliberate reuse of the CLI adapter's wiring constants/helpers rather
# than copies that could drift (see web/README.md):
from main import (
    _INVOICE_SUFFIXES,
    DB_PATH,
    EXIT_CODES,
    _ensure_db,
    _RoutingSource,
    _write_report,
)

INVOICE_DIR = Path("data/invoices")
REPORTS_DIR = Path("reports")

# One pipeline run at a time: the demo DB is shared state and the fixture
# set is small; serializing runs keeps results deterministic.
_RUN_LOCK = threading.Lock()

STAGE_TO_STATUS = {
    "paid": "paid",
    "escalated": "escalated",
    "rejected": "rejected",
}


class WebRunError(Exception):
    """A pipeline run failed at a port boundary (exit-code-3 territory)."""


class ResolveError(Exception):
    """--resolve-equivalent failed (unknown invoice, missing snapshot...)."""


# -- serialization helpers -------------------------------------------------


def _jsonable(value: Any) -> Any:
    """Recursively convert domain objects (pydantic models, Decimal, date)
    into plain JSON-safe Python values."""
    if isinstance(value, BaseModel):
        return json.loads(value.model_dump_json())
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _invoice_summary(invoice: Invoice | None) -> dict | None:
    if invoice is None:
        return None
    return {
        "invoice_number": invoice.invoice_number,
        "vendor": invoice.vendor_parsed or invoice.vendor_raw,
        "amount": str(invoice.amount),
        "currency": invoice.currency,
        "due_date": str(invoice.due_date_parsed) if invoice.due_date_parsed else None,
        "due_date_raw": invoice.due_date_raw,
        "line_items": _jsonable(invoice.line_items),
        "notes": list(invoice.raw_extraction_notes),
    }


def guess_invoice_number(filename: str) -> str | None:
    """Fixture files are named invoice_<n>.<ext>; the ledger keys rows by
    INV-<n>. Heuristic mapping for pre-run status display only -- the
    authoritative number always comes from a run's parsed Invoice."""
    match = re.search(r"(\d{3,})", Path(filename).stem)
    return f"INV-{match.group(1)}" if match else None


# -- environment -----------------------------------------------------------


def ensure_db() -> None:
    _ensure_db()


def live_available() -> bool:
    import os

    return bool(os.environ.get("XAI_API_KEY"))


def validate_filename(filename: str) -> Path:
    """Only bare filenames of known invoice formats inside data/invoices."""
    if Path(filename).name != filename:
        raise WebRunError(f"Invalid filename: {filename!r}")
    path = INVOICE_DIR / filename
    if path.suffix.lower() not in _INVOICE_SUFFIXES:
        raise WebRunError(f"Unsupported invoice format: {filename!r}")
    if not path.is_file():
        raise WebRunError(f"No such invoice file: {filename!r}")
    return path


# -- invoice listing -------------------------------------------------------


def _report_quarantined(invoice_number: str | None) -> bool:
    if not invoice_number:
        return False
    report_path = REPORTS_DIR / f"{invoice_number}.json"
    if not report_path.is_file():
        return False
    try:
        report = json.loads(report_path.read_text())
    except (ValueError, OSError):
        return False
    return any(
        f.get("category") == "DATA_INTEGRITY" and "quarantin" in f.get("message", "").lower()
        for f in report.get("findings", [])
    )


def _status_from_record(record: dict | None) -> tuple[str, str | None]:
    """Map a ledger row to a UI status. Returns (status, decision)."""
    if record is None:
        return "unprocessed", None
    decision = record.get("decision")
    if record.get("paid"):
        return "paid", decision
    if decision == "escalate_to_human":
        return "escalated", decision
    if decision == "reject":
        return "rejected", decision
    if decision == "approve":
        return "approved", decision
    return "unprocessed", decision


def list_invoices() -> list[dict]:
    files = sorted(p for p in INVOICE_DIR.iterdir() if p.suffix.lower() in _INVOICE_SUFFIXES)
    out: list[dict] = []
    with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
        for f in files:
            invoice_number = guess_invoice_number(f.name)
            record = ledger.get_invoice_record(invoice_number) if invoice_number else None
            status, decision = _status_from_record(record)
            quarantined = _report_quarantined(invoice_number)
            out.append(
                {
                    "filename": f.name,
                    "format": f.suffix.lstrip(".").lower(),
                    "invoice_number": invoice_number,
                    "status": status,
                    "decision": decision,
                    "quarantined": quarantined,
                }
            )
    return out


# -- pipeline runs ---------------------------------------------------------


def _run_streamed(
    path: Path,
    ledger: InventoryLedgerMCPClient,
    offline: bool,
) -> tuple[GraphState, list[dict]]:
    """Run one invoice through the same compiled graph main.py uses,
    capturing a per-agent trace from LangGraph's update stream."""
    reasoning = get_reasoning_port(force_offline=offline)
    offline_port = OfflineReasoningAdapter()
    payment = MockPaymentAdapter()
    compiled = build_graph(_RoutingSource(), ledger, reasoning, offline_port, payment)

    state = GraphState(source_path=str(path))
    trace: list[dict] = []
    for update in compiled.stream(state, {"recursion_limit": 50}, stream_mode="updates"):
        for node, delta in update.items():
            if not isinstance(delta, dict):
                continue
            trace.append({"agent": node, "update": _jsonable(delta)})
            state = state.model_copy(update=delta)
    return state, trace


def _result_payload(path: Path, state: GraphState, trace: list[dict], offline: bool, elapsed_ms: int) -> dict:
    decision = state.approval_decision
    return {
        "filename": path.name,
        "invoice": _invoice_summary(state.invoice),
        "invoice_number": state.invoice.invoice_number if state.invoice else None,
        "decision": decision.decision if decision else None,
        "rationale": decision.rationale if decision else None,
        "round": decision.round if decision else None,
        "exit_code": EXIT_CODES[decision.decision] if decision else 3,
        "stage": state.stage,
        "status": STAGE_TO_STATUS.get(state.stage, state.stage),
        "findings": _jsonable(state.findings),
        "repair_rounds": state.ingestion_repair_count,
        "qa_revisions": state.qa_revision_count,
        "mode": "live" if (not offline and live_available()) else "offline",
        "duration_ms": elapsed_ms,
        "trace": trace,
    }


def run_invoice_traced(filename: str, offline: bool = True) -> dict:
    path = validate_filename(filename)
    with _RUN_LOCK:
        started = time.monotonic()
        with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
            try:
                state, trace = _run_streamed(path, ledger, offline)
            except PortError as exc:
                raise WebRunError(f"Pipeline error on {path}: {exc}") from exc
        _write_report(state)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return _result_payload(path, state, trace, offline, elapsed_ms)


def run_all(offline: bool = True) -> dict:
    files = sorted(p for p in INVOICE_DIR.iterdir() if p.suffix.lower() in _INVOICE_SUFFIXES)
    rows: list[dict] = []
    had_error = False
    with _RUN_LOCK:
        started = time.monotonic()
        # One ledger client for the whole batch, exactly like main._run_all:
        # later invoices see inventory already depleted by earlier approvals.
        with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
            for f in files:
                try:
                    state, _trace = _run_streamed(f, ledger, offline)
                except PortError as exc:
                    had_error = True
                    rows.append(
                        {
                            "filename": f.name,
                            "invoice_number": None,
                            "decision": None,
                            "rationale": str(exc),
                            "findings_count": 0,
                            "exit_code": 3,
                            "error": True,
                        }
                    )
                    continue
                _write_report(state)
                decision = state.approval_decision
                rows.append(
                    {
                        "filename": f.name,
                        "invoice_number": state.invoice.invoice_number if state.invoice else None,
                        "decision": decision.decision if decision else None,
                        "rationale": decision.rationale if decision else None,
                        "findings_count": len(state.findings),
                        "exit_code": EXIT_CODES[decision.decision] if decision else 3,
                        "error": False,
                    }
                )
        elapsed_ms = int((time.monotonic() - started) * 1000)
    return {
        "rows": rows,
        "had_error": had_error,
        "mode": "live" if (not offline and live_available()) else "offline",
        "duration_ms": elapsed_ms,
    }


# -- human-in-the-loop (inbox / resolve / report) ---------------------------


def pending_escalations() -> list[dict]:
    with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
        return _jsonable(ledger.list_pending_escalations())


def resolve(invoice_number: str, decision: Decision) -> dict:
    """Web equivalent of `main.py --resolve` (mirrors main._resolve)."""
    with _RUN_LOCK:
        with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
            record = ledger.get_invoice_record(invoice_number)
            if record is None:
                raise ResolveError(f"No ledger record found for {invoice_number}")
            if record.get("paid"):
                return {
                    "invoice_number": invoice_number,
                    "decision": decision,
                    "outcome": "already_paid",
                    "detail": f"{invoice_number} is already paid -- nothing to resolve.",
                }

            snapshot_raw = record.get("escalated_snapshot")
            if not snapshot_raw:
                raise ResolveError(f"No escalation snapshot found for {invoice_number}")
            invoice = Invoice.model_validate_json(snapshot_raw)

            # Preserve the original escalation cause before record_decision
            # overwrites the ledger row (same rationale as main._resolve).
            ledger.append_audit_log(
                invoice_number,
                "pre_resolution_state",
                json.dumps(
                    {
                        "decision": record.get("decision"),
                        "rationale": record.get("rationale"),
                        "round": record.get("round"),
                    }
                ),
            )

            payment = MockPaymentAdapter()
            rationale = f"Resolved via web UI: human decision = {decision}"
            ledger.record_decision(invoice_number, decision, rationale, record.get("round", 1) or 1)

            if decision == "approve":
                payment.pay(
                    invoice.invoice_number,
                    invoice.vendor_parsed or invoice.vendor_raw,
                    invoice.amount,
                )
                line_items = [
                    {"item_name": li.matched_item, "quantity": li.quantity}
                    for li in invoice.line_items
                    if li.matched_item
                ]
                result = ledger.finalize_payment(invoice_number, line_items)
                ledger.append_audit_log(
                    invoice_number, "payment_finalized", f"paid={result.paid} reason={result.reason}"
                )
                return {
                    "invoice_number": invoice_number,
                    "decision": decision,
                    "outcome": "paid" if result.paid else "not_paid",
                    "detail": f"Resolved {invoice_number} -> approved and paid."
                    if result.paid
                    else f"Resolved {invoice_number} -> approved, but payment not finalized ({result.reason}).",
                }

            ledger.append_audit_log(invoice_number, "resolved_rejected", rationale)
            return {
                "invoice_number": invoice_number,
                "decision": decision,
                "outcome": "rejected",
                "detail": f"Resolved {invoice_number} -> rejected.",
            }


def escalation_report() -> dict:
    with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
        report = build_escalation_report(ledger.get_escalation_history())
    return _jsonable(asdict(report))
