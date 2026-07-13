# Production Notes

This prototype is local and offline-capable. Build these next only when their trigger is real.

| Gap | Current position | Build it when |
|---|---|---|
| Payment provider | The mock enforces an invoice-number idempotency key. | Real money moves; forward that key to a provider with durable idempotency. |
| Audit integrity | `audit_log` is append-only by convention, not cryptographically tamper-evident. | The system must withstand disputes or insider tampering. |
| Observability | JSON logs, reports, inbox, and escalation reporting cover a local operator. | Debugging a run needs more than invoice number and timestamps; add a run ID first. |
| Model routing | One Grok model serves the reasoning calls; offline rules are the fallback. | Cost, latency, or provider uptime becomes measurable pressure. |
| Data store | SQLite and a local MCP server keep the demo portable. | Concurrent users or deployment needs require shared infrastructure. |

The extension seams already exist: `backend/core/ports.py` for reasoning and payment adapters, and the MCP ledger boundary for a different database.
