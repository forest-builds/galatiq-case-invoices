"""Web UI driving adapter.

Importing this package makes the moved backend packages (`core`,
`adapters`, `db`) importable for the FastAPI service without requiring
callers to set PYTHONPATH by hand.
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
