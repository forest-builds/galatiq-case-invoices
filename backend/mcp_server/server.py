"""Custom local MCP tool server (AD-4). The only process that opens a
sqlite3 connection to the invoice/inventory database -- no other code in
this repo touches the DB directly.

Exposes exactly 8 tools over stdio transport: the 5 pinned by AD-4
(check_stock, is_duplicate_invoice, record_decision, finalize_payment,
append_audit_log) plus a 6th, read-only get_invoice_record tool, a 7th,
read-only list_pending_escalations tool, and an 8th, read-only
get_escalation_history tool -- documented deviations anticipated by
core.ports.InventoryLedgerPort's docstrings, needed so `main.py --resolve`
/ `--inbox` / `--escalation-report` can look up, list, and analyze
escalated invoices without re-running the pipeline.

Every query is parameterized with sqlite3 `?` placeholders -- zero
string-formatted SQL anywhere in this file. This is a hard security
requirement: the architecture spine explicitly rejected an off-the-shelf
MCP SQLite server because of a disclosed, unpatched SQL-injection
vulnerability in the reference implementation.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

# Allow `python mcp_server/server.py` to be run directly (as a subprocess
# spawned by adapters/mcp_db/client.py) while still importing `db.seed` as
# a package -- add the repo root to sys.path before that import.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from mcp.server.fastmcp import FastMCP  # noqa: E402

from backend.db.seed import resolve_db_path, seed  # noqa: E402

ESCALATED_SNAPSHOT_EVENT = "escalated_snapshot"

# FastMCP defaults to log_level="INFO", which installs its own stderr
# RichHandler inside this subprocess (mcp.server.fastmcp.utilities.logging
# .configure_logging) and prints one "Processing request of type ..." line
# per tool call -- inherited by the parent's terminal and interleaved with
# main.py's own Rich panels. That's a separate logging config from
# backend/main.py's _setup_logging() (which only applies to the parent
# process); WARNING keeps genuine problems visible while dropping the
# per-call noise. logs/pipeline.jsonl is unaffected either way -- it's
# written by the parent process, not this subprocess.
mcp = FastMCP("galatiq-inventory-ledger", log_level="WARNING")

_conn: sqlite3.Connection | None = None


def _db_path() -> str:
    return resolve_db_path()


def _get_conn() -> sqlite3.Connection:
    """Lazily open (and, on first use, seed) the single persistent sqlite3
    connection this server process holds for its lifetime."""
    global _conn
    if _conn is None:
        path = _db_path()
        if not os.path.exists(path):
            seed(path)
        _conn = sqlite3.connect(path, check_same_thread=False)
        _conn.execute("PRAGMA foreign_keys = ON")
    return _conn


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


@mcp.tool()
def check_stock(item_name: str, quantity: int) -> dict:
    """Case-insensitive exact match on inventory.item. Returns
    {"in_stock": bool, "available_qty": int}; available_qty is 0 and
    in_stock is False for an unknown item."""
    conn = _get_conn()
    cur = conn.execute(
        "SELECT stock FROM inventory WHERE item = ? COLLATE NOCASE",
        (item_name,),
    )
    row = cur.fetchone()
    if row is None:
        return {"in_stock": False, "available_qty": 0}
    available_qty = row[0]
    return {"in_stock": available_qty >= quantity, "available_qty": available_qty}


@mcp.tool()
def is_duplicate_invoice(invoice_number: str) -> bool:
    """True if a ledger row already exists for this invoice_number."""
    conn = _get_conn()
    cur = conn.execute(
        "SELECT 1 FROM invoice_ledger WHERE invoice_number = ?",
        (invoice_number,),
    )
    return cur.fetchone() is not None


@mcp.tool()
def record_decision(invoice_number: str, decision: str, rationale: str, round: int) -> None:
    """Upsert into invoice_ledger: insert a new row if invoice_number is
    unseen, otherwise update decision/rationale/round/updated_at in
    place. Called exactly once, after the QA loop terminates."""
    conn = _get_conn()
    now = _now_iso()
    conn.execute(
        """
        INSERT INTO invoice_ledger
            (invoice_number, decision, rationale, round, paid, created_at, updated_at)
        VALUES (?, ?, ?, ?, 0, ?, ?)
        ON CONFLICT(invoice_number) DO UPDATE SET
            decision = excluded.decision,
            rationale = excluded.rationale,
            round = excluded.round,
            updated_at = excluded.updated_at
        """,
        (invoice_number, decision, rationale, round, now, now),
    )
    conn.commit()


@mcp.tool()
def finalize_payment(invoice_number: str, line_items: list[dict]) -> dict:
    """Single atomic transaction (AD-9): if invoice_number is already
    paid, returns {"paid": False, "reason": "already_paid"} WITHOUT
    touching stock. Otherwise marks paid=1 and decrements
    inventory.stock for every line item (clamped at 0, never negative),
    then commits and returns {"paid": True, "reason": None}.

    line_items: list of {"item_name": str, "quantity": int}.
    """
    conn = _get_conn()
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            "SELECT paid FROM invoice_ledger WHERE invoice_number = ?",
            (invoice_number,),
        )
        row = cur.fetchone()
        if row is not None and row[0]:
            conn.commit()
            return {"paid": False, "reason": "already_paid"}

        now = _now_iso()
        if row is None:
            conn.execute(
                """
                INSERT INTO invoice_ledger
                    (invoice_number, decision, rationale, round, paid, created_at, updated_at)
                VALUES (?, NULL, NULL, NULL, 1, ?, ?)
                """,
                (invoice_number, now, now),
            )
        else:
            conn.execute(
                "UPDATE invoice_ledger SET paid = 1, updated_at = ? WHERE invoice_number = ?",
                (now, invoice_number),
            )

        for line in line_items:
            conn.execute(
                "UPDATE inventory SET stock = MAX(stock - ?, 0) WHERE item = ? COLLATE NOCASE",
                (line["quantity"], line["item_name"]),
            )

        conn.commit()
        return {"paid": True, "reason": None}
    except Exception:
        conn.rollback()
        raise


@mcp.tool()
def append_audit_log(invoice_number: str, event: str, detail: str) -> None:
    """Append-only audit trail row."""
    conn = _get_conn()
    conn.execute(
        "INSERT INTO audit_log (invoice_number, event, detail, created_at) VALUES (?, ?, ?, ?)",
        (invoice_number, event, detail, _now_iso()),
    )
    conn.commit()


@mcp.tool()
def get_invoice_record(invoice_number: str) -> dict | None:
    """Read-only, non-AD-4-listed 6th tool (documented deviation, see
    core.ports.InventoryLedgerPort.get_invoice_record). Returns the
    invoice_ledger row merged with the most recent audit_log entry whose
    event == "escalated_snapshot" for this invoice_number (that entry's
    `detail` is a JSON-serialized Invoice snapshot written by the
    pipeline on escalation; returned verbatim as a string under
    "escalated_snapshot", unparsed). Returns None if no ledger row
    exists for invoice_number."""
    conn = _get_conn()
    cur = conn.execute(
        """
        SELECT invoice_number, decision, rationale, round, paid, created_at, updated_at
        FROM invoice_ledger WHERE invoice_number = ?
        """,
        (invoice_number,),
    )
    row = cur.fetchone()
    if row is None:
        return None

    record = {
        "invoice_number": row[0],
        "decision": row[1],
        "rationale": row[2],
        "round": row[3],
        "paid": bool(row[4]),
        "created_at": row[5],
        "updated_at": row[6],
    }

    snap_cur = conn.execute(
        """
        SELECT detail FROM audit_log
        WHERE invoice_number = ? AND event = ?
        ORDER BY id DESC LIMIT 1
        """,
        (invoice_number, ESCALATED_SNAPSHOT_EVENT),
    )
    snap_row = snap_cur.fetchone()
    record["escalated_snapshot"] = snap_row[0] if snap_row is not None else None
    return record


@mcp.tool()
def list_pending_escalations() -> list[dict]:
    """Read-only, non-AD-4-listed 7th tool (documented deviation, see
    core.ports.InventoryLedgerPort.list_pending_escalations). Every
    invoice_ledger row still at decision='escalate_to_human' with paid=0,
    oldest first -- the set of invoices awaiting a human `--resolve` call.
    """
    conn = _get_conn()
    cur = conn.execute(
        """
        SELECT invoice_number, rationale, round, created_at, updated_at
        FROM invoice_ledger
        WHERE decision = 'escalate_to_human' AND paid = 0
        ORDER BY created_at ASC
        """
    )
    return [
        {
            "invoice_number": row[0],
            "rationale": row[1],
            "round": row[2],
            "created_at": row[3],
            "updated_at": row[4],
        }
        for row in cur.fetchall()
    ]


@mcp.tool()
def get_escalation_history() -> list[dict]:
    """Read-only, non-AD-4-listed 8th tool (documented deviation, see
    core.ports.InventoryLedgerPort.get_escalation_history). One row per
    invoice_ledger row with an 'escalated_snapshot' audit_log entry (i.e.
    was escalated at least once), carrying current ledger state plus the
    most recent 'pre_resolution_state' audit_log entry -- present only if
    the invoice has since been resolved via --resolve -- so the original
    escalation cause is recoverable even after the ledger row's rationale
    is overwritten with the human's decision.
    """
    conn = _get_conn()
    cur = conn.execute(
        """
        SELECT
            l.invoice_number, l.decision, l.rationale, l.round,
            l.paid, l.created_at, l.updated_at,
            (
                SELECT detail FROM audit_log
                WHERE invoice_number = l.invoice_number AND event = ?
                ORDER BY id DESC LIMIT 1
            ) AS pre_resolution_state
        FROM invoice_ledger l
        WHERE EXISTS (
            SELECT 1 FROM audit_log a
            WHERE a.invoice_number = l.invoice_number AND a.event = ?
        )
        ORDER BY l.created_at ASC
        """,
        ("pre_resolution_state", ESCALATED_SNAPSHOT_EVENT),
    )
    return [
        {
            "invoice_number": row[0],
            "decision": row[1],
            "rationale": row[2],
            "round": row[3],
            "paid": bool(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
            "pre_resolution_state": row[7],
        }
        for row in cur.fetchall()
    ]


if __name__ == "__main__":
    mcp.run(transport="stdio")
