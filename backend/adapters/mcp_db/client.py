"""adapters/mcp_db (AD-4): the sole implementation of
core.ports.InventoryLedgerPort. Talks to mcp_server/server.py -- a
custom local MCP tool server spawned as a subprocess over stdio -- via
the official `mcp` Python SDK client.

Sync bridge
-----------
LangGraph nodes call Port methods synchronously, but the `mcp` client
API is async (stdio_client + ClientSession). To reconcile that without
forcing every caller onto asyncio, this client owns a dedicated
background thread running its own asyncio event loop for the lifetime
of the client object. The subprocess + ClientSession are started once
(lazily, on first use, via `_ensure_started()` -- or eagerly by calling
`connect()` yourself) and held open across calls; each public method
submits a coroutine to that loop with `run_coroutine_threadsafe(...)`
and blocks the calling thread on the result.

Every tool-call failure (subprocess crash, malformed/error response,
timeout) is normalized into `core.errors.InventoryLedgerError` (or the
more specific `AlreadyPaidError` where documented) -- callers never see
a raw asyncio/mcp exception or a sentinel value.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
from contextlib import AsyncExitStack
from datetime import timedelta
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.core.domain import CheckStockResult, PaymentResult
from backend.core.errors import InventoryLedgerError
from backend.core.ports import InventoryLedgerPort

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_DEFAULT_SERVER_SCRIPT = _REPO_ROOT / "backend" / "mcp_server" / "server.py"

_DEFAULT_TIMEOUT_SECONDS = 30.0


class InventoryLedgerMCPClient(InventoryLedgerPort):
    """Spawns `mcp_server/server.py` as a subprocess and drives it over
    stdio for the lifetime of this object. Use as a context manager
    (`with InventoryLedgerMCPClient(...) as client:`) or call `close()`
    explicitly when done to tear the subprocess down cleanly.
    """

    def __init__(
        self,
        db_path: str | None = None,
        server_script: str | Path = _DEFAULT_SERVER_SCRIPT,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._db_path = db_path
        self._server_script = str(server_script)
        self._timeout_seconds = timeout_seconds

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._session: ClientSession | None = None
        self._exit_stack: AsyncExitStack | None = None
        self._start_lock = threading.Lock()
        self._started = False

    # -- lifecycle ---------------------------------------------------

    def connect(self) -> None:
        """Start the background event-loop thread, spawn the MCP server
        subprocess, and open+initialize the ClientSession. Idempotent --
        safe to call more than once. Also invoked lazily by the first
        tool call if not called explicitly."""
        with self._start_lock:
            if self._started:
                return
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(
                target=self._loop.run_forever, name="mcp-db-client-loop", daemon=True
            )
            self._thread.start()
            try:
                self._run_coro(self._async_connect(), timeout=self._timeout_seconds)
            except Exception as exc:
                self._teardown_loop()
                raise InventoryLedgerError(
                    f"Failed to start/connect to MCP inventory ledger server: {exc}"
                ) from exc
            self._started = True

    async def _async_connect(self) -> None:
        env = dict(os.environ)
        if self._db_path is not None:
            env["INVOICE_DB_PATH"] = self._db_path
        params = StdioServerParameters(
            command=sys.executable,
            args=[self._server_script],
            cwd=str(_REPO_ROOT),
            env=env,
        )
        stack = AsyncExitStack()
        read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        self._exit_stack = stack
        self._session = session

    def close(self) -> None:
        """Tear down the ClientSession and subprocess cleanly, then stop
        the background event loop thread. Safe to call multiple times."""
        with self._start_lock:
            if not self._started:
                return
            try:
                self._run_coro(self._async_close(), timeout=self._timeout_seconds)
            except Exception:
                pass  # best-effort teardown -- nothing sensible to raise to
            self._teardown_loop()
            self._started = False
            self._session = None
            self._exit_stack = None

    async def _async_close(self) -> None:
        if self._exit_stack is not None:
            await self._exit_stack.aclose()

    def _teardown_loop(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)
            if self._thread is not None:
                self._thread.join(timeout=5)
            self._loop.close()
        self._loop = None
        self._thread = None

    def __enter__(self) -> InventoryLedgerMCPClient:
        self.connect()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _ensure_started(self) -> None:
        if not self._started:
            self.connect()

    # -- sync bridge ---------------------------------------------------

    def _run_coro(self, coro: Any, timeout: float) -> Any:
        assert self._loop is not None
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    def _call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Invoke an MCP tool synchronously and decode its result to a
        plain Python value (dict / bool / None / str / int / ...).
        Raises InventoryLedgerError on any failure."""
        self._ensure_started()
        try:
            result = self._run_coro(
                self._session.call_tool(  # type: ignore[union-attr]
                    name,
                    arguments,
                    read_timeout_seconds=timedelta(seconds=self._timeout_seconds),
                ),
                timeout=self._timeout_seconds,
            )
        except Exception as exc:
            raise InventoryLedgerError(
                f"MCP tool call '{name}' failed: {exc}"
            ) from exc

        if result.isError:
            detail = _first_text(result)
            raise InventoryLedgerError(f"MCP tool '{name}' returned an error: {detail}")

        return _decode_result(result)

    # -- InventoryLedgerPort ---------------------------------------------

    def check_stock(self, item_name: str, quantity: int) -> CheckStockResult:
        data = self._call_tool("check_stock", {"item_name": item_name, "quantity": quantity})
        try:
            return CheckStockResult(**data)
        except Exception as exc:
            raise InventoryLedgerError(
                f"Malformed check_stock response: {data!r}"
            ) from exc

    def is_duplicate_invoice(self, invoice_number: str) -> bool:
        data = self._call_tool("is_duplicate_invoice", {"invoice_number": invoice_number})
        if not isinstance(data, bool):
            raise InventoryLedgerError(f"Malformed is_duplicate_invoice response: {data!r}")
        return data

    def record_decision(
        self, invoice_number: str, decision: str, rationale: str, round: int
    ) -> None:
        self._call_tool(
            "record_decision",
            {
                "invoice_number": invoice_number,
                "decision": decision,
                "rationale": rationale,
                "round": round,
            },
        )

    def finalize_payment(self, invoice_number: str, line_items: list[dict]) -> PaymentResult:
        data = self._call_tool(
            "finalize_payment",
            {"invoice_number": invoice_number, "line_items": line_items},
        )
        try:
            return PaymentResult(**data)
        except Exception as exc:
            raise InventoryLedgerError(
                f"Malformed finalize_payment response: {data!r}"
            ) from exc

    def append_audit_log(self, invoice_number: str, event: str, detail: str) -> None:
        self._call_tool(
            "append_audit_log",
            {"invoice_number": invoice_number, "event": event, "detail": detail},
        )

    def get_invoice_record(self, invoice_number: str) -> dict | None:
        data = self._call_tool("get_invoice_record", {"invoice_number": invoice_number})
        if data is not None and not isinstance(data, dict):
            raise InventoryLedgerError(f"Malformed get_invoice_record response: {data!r}")
        return data

    def get_escalation_history(self) -> list[dict]:
        data = self._call_tool("get_escalation_history", {})
        if not isinstance(data, list):
            raise InventoryLedgerError(f"Malformed get_escalation_history response: {data!r}")
        return data

    def list_pending_escalations(self) -> list[dict]:
        data = self._call_tool("list_pending_escalations", {})
        if not isinstance(data, list):
            raise InventoryLedgerError(f"Malformed list_pending_escalations response: {data!r}")
        return data


def _first_text(result: Any) -> str:
    for block in result.content or []:
        text = getattr(block, "text", None)
        if text is not None:
            return text
    return "<no detail>"


def _decode_result(result: Any) -> Any:
    """FastMCP's structured-output behavior varies by declared return
    type: tools returning a bare `dict` currently emit no
    structuredContent (only a JSON text block), while tools returning
    `bool`, `None`, or `dict | None` emit structuredContent, wrapping
    non-object results in {"result": ...}. Handle both shapes rather
    than assuming one."""
    structured = result.structuredContent
    if structured is not None:
        if set(structured.keys()) == {"result"}:
            return structured["result"]
        return structured

    text = _first_text(result)
    if text == "<no detail>":
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError) as exc:
        raise InventoryLedgerError(f"Malformed MCP tool response text: {text!r}") from exc
