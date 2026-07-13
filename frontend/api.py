"""FastAPI app: the web UI driving adapter.

Run from the repo root:

    uv run uvicorn frontend.api:app --port 8000

Serves the built React frontend from frontend/dist at / and the JSON
API under /api. Offline (deterministic reasoning) by default; if
XAI_API_KEY is set, per-run live Grok reasoning can be requested.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from frontend import service

FRONTEND_DIST = Path(__file__).resolve().parent / "dist"


@asynccontextmanager
async def _lifespan(app: FastAPI):
    service.ensure_db()  # seed inventory.db on first boot, like the CLI
    yield


app = FastAPI(
    title="Galatiq Invoice Pipeline",
    description="Web driving adapter over the 5-agent invoice pipeline",
    lifespan=_lifespan,
)


class RunRequest(BaseModel):
    filename: str
    offline: bool = True


class RunAllRequest(BaseModel):
    offline: bool = True


class ResolveRequest(BaseModel):
    invoice_number: str
    decision: Literal["approve", "reject"]


@app.get("/api/status")
def status() -> dict:
    return {
        "name": "Galatiq Invoice Pipeline",
        "live_available": service.live_available(),
        "agents": ["Ingestion", "Validation", "Approval", "QA / Critic", "Payment"],
    }


@app.get("/api/invoices")
def invoices() -> list[dict]:
    return service.list_invoices()


@app.post("/api/upload")
async def upload(file: UploadFile = File(...)) -> dict:
    """Add a new invoice from the UI. Saved to data/uploads/ (never
    data/invoices/, which is the fixed case sample set) and immediately
    visible to /api/invoices, /api/run, and /api/run-all -- same code
    path as every sample fixture, just a different source directory."""
    content = await file.read()
    try:
        return service.save_upload(file.filename or "", content)
    except service.UploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/run")
def run(req: RunRequest) -> dict:
    try:
        return service.run_invoice_traced(req.filename, offline=req.offline)
    except service.WebRunError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/run-all")
def run_all(req: RunAllRequest | None = None) -> dict:
    offline = req.offline if req is not None else True
    return service.run_all(offline=offline)


@app.get("/api/inbox")
def inbox() -> list[dict]:
    return service.pending_escalations()


@app.get("/api/result")
def result(filename: str) -> dict:
    """Stored outcome for an already-processed invoice, without re-running
    the pipeline. Returns {"processed": false} if it was never processed."""
    return service.stored_result(filename)


@app.post("/api/reset")
def reset() -> dict:
    """Wipe the ledger back to the fresh seeded state (for the demo)."""
    return service.reset_demo()


@app.post("/api/resolve")
def resolve(req: ResolveRequest) -> dict:
    try:
        return service.resolve(req.invoice_number, req.decision)
    except service.ResolveError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/escalation-report")
def escalation_report() -> dict:
    return service.escalation_report()


# Serve the built frontend last so /api/* wins the route match. html=True
# makes / serve index.html directly -- one command runs everything.
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
