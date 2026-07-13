"""Idempotent DB schema + seed data for the invoice pipeline (AD-4, AD-9,
AD-12). Safe to call repeatedly -- CREATE TABLE IF NOT EXISTS + INSERT OR
IGNORE. This is the only place table DDL and seed rows are defined; the MCP
server (mcp_server/server.py) calls `seed()` on startup if the DB file does
not yet exist.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = str(REPO_ROOT / "inventory.db")

_SEED_INVENTORY = [
    ("WidgetA", 15, 250.00),
    ("WidgetB", 10, 500.00),
    ("GadgetX", 5, 750.00),
    ("FakeItem", 0, 1000.00),
]

_CREATE_INVENTORY = """
CREATE TABLE IF NOT EXISTS inventory (
    item TEXT PRIMARY KEY,
    stock INTEGER NOT NULL,
    unit_price REAL NOT NULL
)
"""

_CREATE_INVOICE_LEDGER = """
CREATE TABLE IF NOT EXISTS invoice_ledger (
    invoice_number TEXT PRIMARY KEY,
    decision TEXT,
    rationale TEXT,
    round INTEGER,
    paid INTEGER NOT NULL DEFAULT 0,
    created_at TEXT,
    updated_at TEXT
)
"""

_CREATE_AUDIT_LOG = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT,
    event TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL
)
"""


def resolve_db_path(db_path: str | None = None) -> str:
    """Resolution order: explicit arg > INVOICE_DB_PATH env var > default
    "inventory.db" in the repo root."""
    if db_path is not None:
        return db_path
    return os.environ.get("INVOICE_DB_PATH", DEFAULT_DB_PATH)


def seed(db_path: str | None = None) -> None:
    """Create tables (if missing) and insert seed rows (if missing).
    Idempotent -- safe to call on every startup."""
    resolved_path = resolve_db_path(db_path)
    conn = sqlite3.connect(resolved_path)
    try:
        conn.execute(_CREATE_INVENTORY)
        conn.execute(_CREATE_INVOICE_LEDGER)
        conn.execute(_CREATE_AUDIT_LOG)
        conn.executemany(
            "INSERT OR IGNORE INTO inventory (item, stock, unit_price) VALUES (?, ?, ?)",
            _SEED_INVENTORY,
        )
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    seed()
