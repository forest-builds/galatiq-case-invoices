#!/usr/bin/env python3
"""Root CLI compatibility wrapper.

The implementation lives under backend/, but the case brief and Makefile
still use `python main.py ...` as the public command.
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backend import main as _backend_main  # noqa: E402

DB_PATH = _backend_main.DB_PATH
REPORTS_DIR = _backend_main.REPORTS_DIR
LOG_FILE = _backend_main.LOG_FILE
EXIT_CODES = _backend_main.EXIT_CODES
EXIT_ERROR = _backend_main.EXIT_ERROR
_INVOICE_SUFFIXES = _backend_main._INVOICE_SUFFIXES
_RoutingSource = _backend_main._RoutingSource


def _sync_backend_config() -> None:
    _backend_main.DB_PATH = DB_PATH
    _backend_main.REPORTS_DIR = REPORTS_DIR
    _backend_main.LOG_FILE = LOG_FILE


def _ensure_db() -> None:
    _sync_backend_config()
    return _backend_main._ensure_db()


def _write_report(state):
    _sync_backend_config()
    return _backend_main._write_report(state)


def _resolve(invoice_number: str, decision):
    _sync_backend_config()
    return _backend_main._resolve(invoice_number, decision)


def main() -> int:
    _sync_backend_config()
    return _backend_main.main()


if __name__ == "__main__":
    sys.exit(main())
