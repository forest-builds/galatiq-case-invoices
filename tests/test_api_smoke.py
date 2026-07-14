"""Smoke tests for the FastAPI HTTP layer (frontend/api.py): routing,
request/response models, status codes, and JSON serialization.

tests/test_web_service.py already covers the service layer directly by
calling frontend.service functions against a temp DB. This file closes
the gap above that -- going through fastapi.testclient.TestClient so the
actual HTTP routes, Pydantic request models, and status-code mapping are
exercised too.

Isolation mirrors test_web_service.py's temp_env fixture (temp DB via
backend.db.seed.seed(), service.DB_PATH/REPORTS_DIR monkeypatched), but
also patches main.DB_PATH/main.REPORTS_DIR: frontend.api.app's lifespan
calls service.ensure_db() on startup, which runs main._ensure_db() --
that function reads main's own module-level DB_PATH/REPORTS_DIR, while
service captured its own copies of those names at import via
`from main import ...`, so both bindings must be patched. Both must be
set before TestClient(app) triggers the lifespan startup event, which is
why the fixture uses `with TestClient(app) as client` rather than
constructing TestClient bare.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import main
from backend.db.seed import seed
from frontend import service
from frontend.api import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test.db")
    reports_dir = tmp_path / "reports"
    seed(db_path)

    monkeypatch.setattr(service, "DB_PATH", db_path)
    monkeypatch.setattr(service, "REPORTS_DIR", reports_dir)
    monkeypatch.setattr(main, "DB_PATH", db_path)
    monkeypatch.setattr(main, "REPORTS_DIR", reports_dir)

    with TestClient(app) as test_client:
        yield test_client


def test_status_endpoint_returns_expected_shape(client):
    resp = client.get("/api/status")

    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "Galatiq Invoice Pipeline"
    assert isinstance(body["live_available"], bool)
    assert body["agents"] == ["Ingestion", "Validation", "Approval", "QA / Critic", "Payment"]


def test_invoices_endpoint_lists_known_fixtures(client):
    resp = client.get("/api/invoices")

    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    by_filename = {row["filename"]: row for row in body}
    assert "invoice_1001.txt" in by_filename
    row = by_filename["invoice_1001.txt"]
    assert row["status"] == "unprocessed"
    assert row["source"] == "sample"


def test_run_endpoint_processes_clean_invoice_end_to_end(client):
    resp = client.post("/api/run", json={"filename": "invoice_1001.txt", "offline": True})

    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "approve"
    assert body["invoice_number"]
    assert body["status"] == "paid"
    assert body["trace"]
    agents = {step["agent"] for step in body["trace"]}
    assert {"ingestion", "validation", "approval", "qa_critic", "finalize"} <= agents


def test_run_endpoint_rejects_unknown_filename(client):
    resp = client.post(
        "/api/run", json={"filename": "invoice_9999_does_not_exist.txt", "offline": True}
    )

    assert resp.status_code == 400
