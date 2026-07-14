#!/usr/bin/env python3
"""CLI entry point (AD-8, operational envelope).

    python main.py --invoice_path=data/invoices/invoice_1001.txt
    python main.py --all
    python main.py --invoice_path=... --offline
    python main.py --inbox
    python main.py --resolve=INV-1014 --decision=approve
    python main.py --escalation-report

This is the CLI driving adapter and the single entry point every run funnels
through: the case brief invokes `python main.py ...` from the repo root, and
the web UI reuses the same wiring via `frontend.service`'s `from main import`.
The application core, adapters, and ports live under backend/; this file
depends inward on them, never the reverse.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.logging import RichHandler
from rich.panel import Panel
from rich.table import Table

from backend.adapters.mcp_db import InventoryLedgerMCPClient
from backend.adapters.parsers import parse_invoice
from backend.adapters.payment import MockPaymentAdapter
from backend.adapters.reasoning import get_reasoning_port
from backend.adapters.reasoning.offline import OfflineReasoningAdapter
from backend.core.analysis import build_escalation_report
from backend.core.domain import Decision, GraphState, Invoice
from backend.core.errors import PortError
from backend.core.graph import run_invoice
from backend.core.ports import InvoiceSourcePort
from backend.db.seed import REPO_ROOT, resolve_db_path, seed

# Pick up XAI_API_KEY (and anything else) from a .env file at the repo root
# if one exists, without ever overriding a real environment variable that's
# already set. This is the one place every entrypoint funnels through --
# the CLI directly, and the web UI via `frontend.service`'s `from main
# import ...` -- so one load_dotenv() call here covers both.
load_dotenv(REPO_ROOT / ".env")

console = Console()

EXIT_CODES: dict[str, int] = {"approve": 0, "reject": 1, "escalate_to_human": 2}
EXIT_ERROR = 3

DB_PATH = resolve_db_path()
REPORTS_DIR = REPO_ROOT / "reports"
LOG_FILE = Path(os.environ.get("LOG_FILE", str(REPO_ROOT / "logs" / "pipeline.jsonl")))


class _JsonLinesFormatter(logging.Formatter):
    """One JSON object per line: timestamp, level, logger name, message.
    Machine-parseable observability alongside the human-readable Rich
    console output -- not a tracing platform, just grep/jq-able facts."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload)

# Formats we will batch-pick up from data/invoices/. Quarantine still
# handles unknown extensions if someone passes --invoice_path explicitly.
_INVOICE_SUFFIXES = {".txt", ".csv", ".json", ".xml", ".pdf", ".xlsx", ".xlsm"}


class _RoutingSource(InvoiceSourcePort):
    """Thin InvoiceSourcePort that dispatches via content sniff + extension
    fallback (adapters/parsers owns detection and quarantine)."""

    def parse(self, path: str):
        return parse_invoice(path)


def _setup_logging() -> None:
    level = os.environ.get("LOG_LEVEL", "INFO").upper()

    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(LOG_FILE)
    file_handler.setFormatter(_JsonLinesFormatter())

    logging.basicConfig(
        level=level,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[
            RichHandler(console=console, show_path=False, rich_tracebacks=True),
            file_handler,
        ],
        force=True,
    )


def _ensure_db() -> None:
    if not Path(DB_PATH).exists():
        console.print(f"[dim]No inventory DB found at {DB_PATH!r} -- seeding...[/dim]")
        seed(DB_PATH)


def _render_result(path: str, state: GraphState) -> None:
    decision = state.approval_decision
    invoice = state.invoice
    assert decision is not None and invoice is not None

    color = {"approve": "green", "reject": "red", "escalate_to_human": "yellow"}[decision.decision]
    panel_body = (
        f"[bold]{invoice.invoice_number}[/bold] -- {invoice.vendor_parsed or invoice.vendor_raw}\n"
        f"Amount: {invoice.amount}\n\n"
        f"[{color}]{decision.decision.upper()}[/{color}] (round {decision.round})\n"
        f"{decision.rationale}"
    )
    console.print(Panel(panel_body, title=path, border_style=color))

    if state.findings:
        table = Table(title="Findings", show_lines=False)
        table.add_column("Category")
        table.add_column("Severity")
        table.add_column("Message")
        for f in state.findings:
            sev_color = {"CRITICAL": "red", "WARNING": "yellow", "INFO": "cyan"}[f.severity]
            table.add_row(f.category, f"[{sev_color}]{f.severity}[/{sev_color}]", f.message)
        console.print(table)


def _write_report(state: GraphState) -> None:
    REPORTS_DIR.mkdir(exist_ok=True)
    invoice = state.invoice
    assert invoice is not None
    report_path = REPORTS_DIR / f"{invoice.invoice_number}.json"
    report_path.write_text(
        json.dumps(
            {
                "invoice_number": invoice.invoice_number,
                "vendor": invoice.vendor_parsed or invoice.vendor_raw,
                "amount": str(invoice.amount),
                "decision": state.approval_decision.decision if state.approval_decision else None,
                "rationale": state.approval_decision.rationale if state.approval_decision else None,
                "round": state.approval_decision.round if state.approval_decision else None,
                "findings": [f.model_dump() for f in state.findings],
                "stage": state.stage,
            },
            indent=2,
            default=str,
        )
    )


def _run_one(path: str, force_offline: bool) -> int:
    ledger = InventoryLedgerMCPClient(db_path=DB_PATH)
    try:
        reasoning = get_reasoning_port(force_offline=force_offline)
        offline = OfflineReasoningAdapter()
        payment = MockPaymentAdapter()
        try:
            state = run_invoice(path, _RoutingSource(), ledger, reasoning, offline, payment)
        except PortError as exc:
            console.print(f"[bold red]Pipeline error on {path}: {exc}[/bold red]")
            return EXIT_ERROR
        _render_result(path, state)
        _write_report(state)
        assert state.approval_decision is not None
        return EXIT_CODES[state.approval_decision.decision]
    finally:
        ledger.close()


def _run_all(force_offline: bool) -> int:
    invoice_dir = Path("data/invoices")
    files = sorted(p for p in invoice_dir.iterdir() if p.suffix.lower() in _INVOICE_SUFFIXES)

    summary = Table(title="Batch Summary")
    summary.add_column("File")
    summary.add_column("Invoice #")
    summary.add_column("Decision")
    summary.add_column("Findings")

    had_error = False
    ledger = InventoryLedgerMCPClient(db_path=DB_PATH)
    try:
        reasoning = get_reasoning_port(force_offline=force_offline)
        offline = OfflineReasoningAdapter()
        payment = MockPaymentAdapter()
        for f in files:
            try:
                state = run_invoice(str(f), _RoutingSource(), ledger, reasoning, offline, payment)
            except PortError as exc:
                console.print(f"[bold red]Pipeline error on {f}: {exc}[/bold red]")
                had_error = True
                continue
            _render_result(str(f), state)
            _write_report(state)
            assert state.invoice is not None and state.approval_decision is not None
            color = {"approve": "green", "reject": "red", "escalate_to_human": "yellow"}[
                state.approval_decision.decision
            ]
            summary.add_row(
                f.name,
                state.invoice.invoice_number,
                f"[{color}]{state.approval_decision.decision}[/{color}]",
                str(len(state.findings)),
            )
    finally:
        ledger.close()

    console.print(summary)
    return EXIT_ERROR if had_error else 0


def _escalation_report() -> int:
    """Offline, human-reviewed summary of past escalations and their
    resolutions (AD-analysis: descriptive only, never fed back into
    Approval/QA decisioning -- see core/analysis.py)."""
    ledger = InventoryLedgerMCPClient(db_path=DB_PATH)
    try:
        report = build_escalation_report(ledger.get_escalation_history())

        summary = (
            f"Ever escalated: {report.total_ever_escalated}\n"
            f"Pending: {report.pending_count}\n"
            f"Resolved: {report.resolved_count} "
            f"(approved={report.resolved_approved}, rejected={report.resolved_rejected})"
        )
        console.print(Panel(summary, title="Escalation Report", border_style="cyan"))

        if report.cause_breakdown:
            causes = Table(title="Escalation Causes (finding categories named in rationale)")
            causes.add_column("Category")
            causes.add_column("Count")
            for category, count in report.cause_breakdown.items():
                causes.add_row(category, str(count))
            console.print(causes)

        if report.records:
            detail = Table(title="Escalations")
            detail.add_column("Invoice #")
            detail.add_column("Status")
            detail.add_column("Human Decision")
            detail.add_column("Causes")
            for r in report.records:
                if r.status == "paid_before_duplicate_flag":
                    # No human ever decided this one via --resolve -- it was
                    # already paid before a later duplicate submission got
                    # escalated -- so render the ledger's actual state
                    # instead of a blank dash that would look unresolved.
                    human_decision_display = "paid (pre-existing)"
                else:
                    human_decision_display = r.human_decision or "-"
                detail.add_row(r.invoice_number, r.status, human_decision_display, ", ".join(r.causes) or "-")
            console.print(detail)

        return 0
    finally:
        ledger.close()


def _inbox() -> int:
    ledger = InventoryLedgerMCPClient(db_path=DB_PATH)
    try:
        records = ledger.list_pending_escalations()
        if not records:
            console.print("[green]No pending escalations.[/green]")
            return 0

        table = Table(title="Pending Escalations")
        table.add_column("Invoice #")
        table.add_column("Round")
        table.add_column("Escalated At")
        table.add_column("Rationale")
        for r in records:
            table.add_row(r["invoice_number"], str(r["round"]), r["created_at"], r["rationale"] or "")
        console.print(table)
        console.print(
            f"[yellow]{len(records)} invoice(s) awaiting resolution -- "
            "run --resolve=<invoice_number> --decision=approve|reject[/yellow]"
        )
        return 0
    finally:
        ledger.close()


def _resolve(invoice_number: str, decision: Decision) -> int:
    ledger = InventoryLedgerMCPClient(db_path=DB_PATH)
    try:
        record = ledger.get_invoice_record(invoice_number)
        if record is None:
            console.print(f"[bold red]No ledger record found for {invoice_number}[/bold red]")
            return EXIT_ERROR
        if record.get("paid"):
            console.print(f"[yellow]{invoice_number} is already paid -- nothing to resolve.[/yellow]")
            return 0

        snapshot_raw = record.get("escalated_snapshot")
        if not snapshot_raw:
            console.print(f"[bold red]No escalation snapshot found for {invoice_number}[/bold red]")
            return EXIT_ERROR
        invoice = Invoice.model_validate_json(snapshot_raw)

        # Preserve the pre-resolution decision/rationale/round before
        # record_decision overwrites the ledger row below -- otherwise the
        # original escalation cause is lost forever once a human resolves
        # it, and --escalation-report has nothing to recover it from.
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
        rationale = f"Resolved via --resolve: human decision = {decision}"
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
            ledger.append_audit_log(invoice_number, "payment_finalized", f"paid={result.paid} reason={result.reason}")
            console.print(f"[green]Resolved {invoice_number} -> approved and paid.[/green]")
            return 0

        ledger.append_audit_log(invoice_number, "resolved_rejected", rationale)
        console.print(f"[red]Resolved {invoice_number} -> rejected.[/red]")
        return 1
    finally:
        ledger.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Galatiq invoice processing pipeline")
    parser.add_argument("--invoice_path", help="Path to a single invoice file")
    parser.add_argument("--all", action="store_true", help="Process every file in data/invoices/")
    parser.add_argument("--offline", action="store_true", help="Force the offline rules-only reasoning adapter")
    parser.add_argument(
        "--inbox", action="store_true", help="List invoices currently escalated and awaiting --resolve"
    )
    parser.add_argument("--resolve", metavar="INVOICE_NUMBER", help="Resolve a previously escalated invoice")
    parser.add_argument(
        "--decision", choices=["approve", "reject"], help="Human decision for --resolve (required with --resolve)"
    )
    parser.add_argument(
        "--escalation-report",
        action="store_true",
        dest="escalation_report",
        help="Print a summary of past escalations and their human resolutions",
    )
    args = parser.parse_args()

    _setup_logging()
    _ensure_db()

    if args.escalation_report:
        return _escalation_report()

    if args.inbox:
        return _inbox()

    if args.resolve:
        if not args.decision:
            console.print("[bold red]--resolve requires --decision=approve|reject[/bold red]")
            return EXIT_ERROR
        return _resolve(args.resolve, args.decision)

    if args.all:
        return _run_all(args.offline)

    if args.invoice_path:
        return _run_one(args.invoice_path, args.offline)

    console.print(
        "[bold red]Specify --invoice_path, --all, --inbox, --resolve, or --escalation-report. See --help.[/bold red]"
    )
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
