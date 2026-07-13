from pathlib import Path

from backend.db.seed import REPO_ROOT, resolve_db_path
from backend.mcp_server.server import _db_path


def test_default_inventory_db_is_repo_root(monkeypatch):
    monkeypatch.delenv("INVOICE_DB_PATH", raising=False)

    expected = REPO_ROOT / "inventory.db"

    assert Path(resolve_db_path()).is_absolute()
    assert Path(resolve_db_path()) == expected
    assert Path(_db_path()) == expected
