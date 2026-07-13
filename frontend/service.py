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
import shutil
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
from db.seed import seed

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
# User-uploaded invoices live in their own directory, never inside
# INVOICE_DIR -- that directory is the case's fixed sample set (the
# shipped demo data, verified byte-for-byte against the assignment) and
# must never be mutated by a runtime action like an upload.
UPLOAD_DIR = Path("data/uploads")
REPORTS_DIR = Path("reports")

_MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB is generous for a single invoice


class UploadError(Exception):
    """A POST /api/upload request was rejected (bad name/type/size/dup)."""


def _invoice_dirs() -> list[Path]:
    return [INVOICE_DIR, UPLOAD_DIR] if UPLOAD_DIR.is_dir() else [INVOICE_DIR]


def _all_invoice_files() -> list[Path]:
    files: list[Path] = []
    for d in _invoice_dirs():
        files.extend(p for p in d.iterdir() if p.suffix.lower() in _INVOICE_SUFFIXES)
    return sorted(files, key=lambda p: p.name)

# One pipeline run at a time: the demo DB is shared state and the fixture
# set is small; serializing runs keeps results deterministic.
_RUN_LOCK = threading.Lock()

STAGE_TO_STATUS = {
    "paid": "paid",
    "escalated": "escalated",
    "rejected": "rejected",
}

# Priority order for surfacing the single dominant escalation reason on an
# inbox card. The three escalate-driving categories always carry
# CRITICAL weight in the decision policy (adapters/reasoning/offline.py),
# so they outrank the WARNING-weight categories below them. Rationales
# name their driving findings as "<CATEGORY> - <message>" segments, so a
# substring scan in priority order recovers the dominant one.
_REASON_PRIORITY: tuple[str, ...] = (
    "FRAUD_SIGNAL",
    "CURRENCY_MISMATCH",
    "DUPLICATE_INVOICE",
    "STOCK_EXCEEDED",
    "UNKNOWN_ITEM",
    "MATH_MISMATCH",
    "PRICE_DEVIATION",
    "DATA_INTEGRITY",
)
_FALLBACK_REASON = "NEEDS_REVIEW"


def _primary_reason(rationale: str | None) -> str:
    """Pick the single most important finding category named in an
    escalation rationale, CRITICAL-weight categories first. Always returns
    something (falls back to a generic marker) so the card never renders
    an empty reason."""
    text = rationale or ""
    for category in _REASON_PRIORITY:
        if category in text:
            return category
    return _FALLBACK_REASON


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


def _candidate_invoice_numbers(filename: str) -> list[str]:
    """Realistic ledger-key variants for a fixture filename. The number
    parsed from an invoice's *contents* doesn't always match the clean
    INV-<n> form guessed from its name -- some fixtures are deliberately
    messy and carry a bare number ('1002') or a space ('INV 1012'). Trying
    these shapes lets status/lookup reflect the ledger truth instead of a
    single guess that silently misses."""
    match = re.search(r"(\d{3,})", Path(filename).stem)
    if not match:
        return []
    n = match.group(1)
    return [f"INV-{n}", n, f"INV {n}", f"INV{n}"]


def _filename_index_path() -> Path:
    return REPORTS_DIR / ".filename_index.json"


def _remember_filename(filename: str, invoice_number: str) -> None:
    """Record the real filename -> invoice_number mapping learned from an
    actual run. Digit-guessing a number out of a filename only works for
    the case's own invoice_<n>.<ext> fixtures -- a user-uploaded file can
    be named anything, so once we've genuinely seen its parsed number we
    remember it instead of guessing forever. Lives inside REPORTS_DIR on
    purpose: reset_demo() already wipes that directory, which keeps this
    index self-cleaning on every reset with no separate teardown path."""
    path = _filename_index_path()
    index: dict[str, str] = {}
    if path.is_file():
        try:
            index = json.loads(path.read_text())
        except ValueError:
            index = {}
    index[filename] = invoice_number
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index))


def _indexed_invoice_number(filename: str) -> str | None:
    path = _filename_index_path()
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text()).get(filename)
    except ValueError:
        return None


def _resolve_ledger_record(
    ledger: InventoryLedgerMCPClient, filename: str
) -> tuple[str | None, dict | None]:
    """Find the ledger row for a file by trying, in order: the number we
    actually observed from a prior run of this exact filename (reliable,
    works for any filename), then the realistic filename-guess variants
    (covers the case's own fixtures before they've ever been run). Returns
    (actual_invoice_number, record) for the first key that exists, so
    downstream display and actions use the real ledger key, not a guess.
    Falls back to (best_guess, None) when the invoice hasn't been
    processed yet and nothing is indexed for it."""
    candidates = [n for n in (_indexed_invoice_number(filename),) if n]
    candidates += [n for n in _candidate_invoice_numbers(filename) if n not in candidates]
    for number in candidates:
        record = ledger.get_invoice_record(number)
        if record is not None:
            return number, record
    return (candidates[0] if candidates else None), None


# -- environment -----------------------------------------------------------


def ensure_db() -> None:
    _ensure_db()


def live_available() -> bool:
    import os

    return bool(os.environ.get("XAI_API_KEY"))


def validate_filename(filename: str) -> Path:
    """Only bare filenames of known invoice formats inside data/invoices or
    data/uploads -- never a path (no traversal), never another directory."""
    if Path(filename).name != filename:
        raise WebRunError(f"Invalid filename: {filename!r}")
    if Path(filename).suffix.lower() not in _INVOICE_SUFFIXES:
        raise WebRunError(f"Unsupported invoice format: {filename!r}")
    for d in _invoice_dirs():
        path = d / filename
        if path.is_file():
            return path
    raise WebRunError(f"No such invoice file: {filename!r}")


# -- invoice listing -------------------------------------------------------


def _read_report(invoice_number: str | None) -> dict | None:
    """The per-invoice JSON report main._write_report drops in reports/.
    Filesystem, not the ledger -- fine to read directly (the hexagonal
    boundary is only about DB access). Returns None if absent/unreadable."""
    if not invoice_number:
        return None
    report_path = REPORTS_DIR / f"{invoice_number}.json"
    if not report_path.is_file():
        return None
    try:
        return json.loads(report_path.read_text())
    except (ValueError, OSError):
        return None


def _report_quarantined(invoice_number: str | None) -> bool:
    report = _read_report(invoice_number)
    if report is None:
        return False
    return any(
        f.get("category") == "DATA_INTEGRITY" and "quarantin" in f.get("message", "").lower()
        for f in report.get("findings", [])
    )


def _snapshot_invoice(record: dict | None) -> Invoice | None:
    """Rehydrate the full Invoice from a ledger row's escalated_snapshot
    (written by the payment agent on escalation). None if the row has no
    snapshot or it fails to validate."""
    if not record:
        return None
    snapshot_raw = record.get("escalated_snapshot")
    if not snapshot_raw:
        return None
    try:
        return Invoice.model_validate_json(snapshot_raw)
    except ValueError:
        return None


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


def _invoice_row(f: Path, ledger: InventoryLedgerMCPClient) -> dict:
    invoice_number, record = _resolve_ledger_record(ledger, f.name)
    status, decision = _status_from_record(record)
    quarantined = _report_quarantined(invoice_number)
    return {
        "filename": f.name,
        "format": f.suffix.lstrip(".").lower(),
        "invoice_number": invoice_number,
        "status": status,
        "decision": decision,
        "quarantined": quarantined,
        "source": "sample" if f.parent == INVOICE_DIR else "uploaded",
    }


def list_invoices() -> list[dict]:
    with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
        return [_invoice_row(f, ledger) for f in _all_invoice_files()]


def save_upload(filename: str, content: bytes) -> dict:
    """Save a user-uploaded invoice into data/uploads/ (never data/invoices/
    -- that directory is the fixed case sample set) and return its row in
    the same shape list_invoices() uses, so the UI can drop it straight
    into state without a second round trip."""
    name = Path(filename).name
    if not name or name != filename:
        raise UploadError(f"Invalid filename: {filename!r}")
    suffix = Path(name).suffix.lower()
    if suffix not in _INVOICE_SUFFIXES:
        raise UploadError(
            f"Unsupported file type {suffix!r} -- expected one of {sorted(_INVOICE_SUFFIXES)}"
        )
    if len(content) == 0:
        raise UploadError("Empty file")
    if len(content) > _MAX_UPLOAD_BYTES:
        raise UploadError(f"File too large -- max {_MAX_UPLOAD_BYTES // (1024 * 1024)} MB")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    for d in (INVOICE_DIR, UPLOAD_DIR):
        if (d / name).exists():
            raise UploadError(f"A file named {name!r} already exists -- rename it and try again")

    path = UPLOAD_DIR / name
    path.write_bytes(content)

    with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
        return _invoice_row(path, ledger)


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
        if state.invoice is not None:
            _remember_filename(path.name, state.invoice.invoice_number)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return _result_payload(path, state, trace, offline, elapsed_ms)


def run_all(offline: bool = True) -> dict:
    files = _all_invoice_files()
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
                if state.invoice is not None:
                    _remember_filename(f.name, state.invoice.invoice_number)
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
    """Enriched inbox: each pending escalation carries vendor + amount
    (rehydrated from the escalated_snapshot) and a single primary_reason
    so the React inbox can render a scannable card without re-running the
    pipeline. Raw ledger fields (rationale, round, timestamps) are kept."""
    with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
        pending = ledger.list_pending_escalations()
        enriched: list[dict] = []
        for item in pending:
            invoice_number = item["invoice_number"]
            record = ledger.get_invoice_record(invoice_number)
            invoice = _snapshot_invoice(record)
            rationale = item.get("rationale")
            enriched.append(
                {
                    "invoice_number": invoice_number,
                    "vendor": (invoice.vendor_parsed or invoice.vendor_raw) if invoice else None,
                    "amount": _amount_obj(invoice),
                    "primary_reason": _primary_reason(rationale),
                    "round": item.get("round"),
                    "escalated_at": item.get("created_at"),
                    "rationale": rationale,
                    "created_at": item.get("created_at"),
                    "updated_at": item.get("updated_at"),
                }
            )
    return enriched


def _amount_obj(invoice: Invoice | None) -> dict | None:
    """{value, currency} for an inbox card. value is a string to preserve
    exact monetary precision (money is Decimal, never a float)."""
    if invoice is None:
        return None
    return {"value": str(invoice.amount.value), "currency": invoice.amount.currency}


def stored_result(filename: str) -> dict:
    """The SMART lookup: return the stored outcome of an already-processed
    invoice instead of re-running it into a DUPLICATE_INVOICE escalation.

    Resolves filename -> invoice_number, reads the ledger row. If the
    invoice has never been processed (no row, or a row with neither a
    decision nor a payment), returns {"processed": False}. Otherwise
    surfaces the recorded decision/rationale/status plus an invoice
    summary (from the escalated_snapshot when present, else the report
    file) and best-effort findings (from the report file, [] if absent).
    """
    with InventoryLedgerMCPClient(db_path=DB_PATH) as ledger:
        invoice_number, record = _resolve_ledger_record(ledger, filename)

    if record is None:
        return {"processed": False}
    decision = record.get("decision")
    if decision is None and not record.get("paid"):
        return {"processed": False}

    status, _ = _status_from_record(record)
    if _report_quarantined(invoice_number):
        status = "quarantined"

    report = _read_report(invoice_number)
    invoice = _snapshot_invoice(record)
    if invoice is not None:
        invoice_summary: dict | None = _invoice_summary(invoice)
    elif report is not None:
        invoice_summary = {
            "invoice_number": report.get("invoice_number"),
            "vendor": report.get("vendor"),
            "amount": report.get("amount"),
        }
    else:
        invoice_summary = None

    findings = report.get("findings", []) if report else []

    return {
        "processed": True,
        "invoice_number": invoice_number,
        "decision": decision,
        "rationale": record.get("rationale"),
        "status": status,
        "invoice": invoice_summary,
        "findings": _jsonable(findings),
    }


def reset_demo() -> dict:
    """Wipe the ledger back to the seeded starting state -- the fresh
    ledger a `make clean` + first run would begin from. Deletes and
    reseeds inventory.db and clears the generated per-invoice reports.
    Safe and idempotent; serialized against pipeline runs via _RUN_LOCK."""
    with _RUN_LOCK:
        db_file = Path(DB_PATH)
        if db_file.exists():
            db_file.unlink()
        shutil.rmtree(REPORTS_DIR, ignore_errors=True)
        seed(DB_PATH)
    return {"ok": True}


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
