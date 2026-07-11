## Problem / Goal

Design a defensible multi-agent architecture for the invoice pipeline case (agent count/roles, ingestion pipeline shape, human-in-loop points, tool use, observability/audit) that differentiates from the ~18 other forks and closes the segregation-of-duties gap identified in the root-cause business story, before build begins.

## Decisions (MoSCoW)

### Must
- LangGraph as the orchestration framework.
- 4 stage-agents (core pipeline stages).
- Deterministic ingestion pipeline with agent-based verification layered on top (not agent-driven ingestion).
- All DB access goes through a local MCP tool server — no raw sqlite3 calls from agents.
- Deterministic math tools for all arithmetic — no LLM-computed math.
- Self-correction / critique loops built into the pipeline (present in Validation and Approval stages).
- Human-in-the-loop escalation as a first-class outcome (a third path alongside approve/reject, not an error fallback).
- Invoice ledger to enforce segregation of duties.

### Should
- Tamper-evident audit log.
- Offline / no-API-key mode.
- Fuzzy OCR-based line-item matching.
- Currency-mismatch detection with escalation.

### Could
- Langfuse/LiteLLM tracing for observability.
- Additional agents for obscure/edge tasks beyond the 4 core stages.

### Won't (this round)
- Postgres — staying on SQLite per README.
- Web UI — headless CLI confirmed.

## Open Items to Resolve During Build

- **MCP DB server reference**: https://github.com/Souhar-dya/mcp-db-server — starting point for the DB MCP tool server implementation. Delegate its build-out to a subagent rather than building from scratch; not yet integrated or evaluated.
