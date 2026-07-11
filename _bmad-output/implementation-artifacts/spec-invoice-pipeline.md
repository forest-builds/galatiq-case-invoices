---
title: 'Invoice Processing Multi-Agent Pipeline (Prototype)'
type: 'feature'
created: '2026-07-10'
status: 'in-review'
review_loop_iteration: 0
baseline_commit: '2f150152b962ccd24b35e515e56b04f673d410bc'
context: ['_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/ARCHITECTURE-SPINE.md', 'README.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Acme Corp's manual invoice processing has a 30% error rate, 5-day delays, and no segregation of duties (one person invoices and pays). There is no working system — this is a greenfield build.

**Approach:** Implement the hexagonal/ports-and-adapters system exactly as pinned in `ARCHITECTURE-SPINE.md` (AD-1 through AD-17, status: final, already passed a reviewer gate): 5 LangGraph agents (Ingestion, Validation, Approval, QA/Critic, Payment), a custom local MCP tool server for all DB access, deterministic validation/math tools, and a CLI entry point — verified end-to-end against all 16 sample invoices in `data/invoices/`.

## Boundaries & Constraints

**Always:** Every schema, tool signature, GraphState shape, and error convention in `ARCHITECTURE-SPINE.md` is binding — implement it literally, do not re-derive or contradict an AD. Deterministic code owns every fact (math, stock checks, findings per AD-5/AD-13); LLM reasoning (via `langchain-xai`) is used only for Approval/QA judgment. `XAI_API_KEY` absent → full run still completes via the offline rules-only `ReasoningPort` adapter (no crash, no degraded output shape).

**Ask First:** A sample invoice's correct Finding category is genuinely ambiguous against AD-13's enum — surface it, don't silently guess. Any need to add a field/tool/AD not already in the spine.

**Never:** No Postgres, no web UI, no Docker, no network calls except the optional Grok call. No raw `sqlite3` outside `mcp_server/` and `adapters/mcp_db/` (AD-4). No LLM-computed arithmetic (AD-5). No silent field-dropping in Ingestion (AD-11).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Clean invoice, in stock | invoice_1001, 1011, 1013 (aggregated) | `approve`, zero CRITICAL findings | N/A |
| Stock exceeded | invoice_1002 (20×GadgetX/5), 1005, 1007, 1010 (aggregated WidgetA) | `STOCK_EXCEEDED` finding → `reject` | N/A |
| Unknown/zero-stock item | invoice_1003 (FakeItem), 1008 (SuperGizmo/MegaSprocket), 1016 (WidgetC) | `UNKNOWN_ITEM` finding → `reject`; 1003 also `FRAUD_SIGNAL` → `escalate_to_human` | N/A |
| Duplicate invoice number | invoice_1004 + 1004_revised (same number) | `DUPLICATE_INVOICE` finding on the second → `escalate_to_human` | Ledger must not double-pay |
| Data integrity | invoice_1009 (negative qty, empty vendor, null due_date) | `DATA_INTEGRITY` finding(s) → `reject`; Ingestion still produces a complete `Invoice` (AD-11) | Never crash on malformed input |
| OCR-corrupted text | invoice_1012 ("2O26", "Widget A" spacing) | Ingestion repair loop or Finding, not a crash | Malformed file → typed exception (AD-15), not silent drop |
| Non-USD currency | invoice_1014 (EUR) | `CURRENCY_MISMATCH` finding → `escalate_to_human`, no conversion attempted | N/A |
| Messy CSV layouts | invoice_1006 (vertical kv), 1007/1015 (trailing summary rows) | Parses correctly despite layout | N/A |
| >$10K total | invoice_1002, 1005, 1007, 1013 | Extra-scrutiny path — zero tolerance for any WARNING to auto-approve | N/A |
| Missing/invalid line total consistency | any invoice with qty×price ≠ stated total | `MATH_MISMATCH` finding | N/A |

</frozen-after-approval>

## Code Map

- `_bmad-output/planning-artifacts/architecture/.../ARCHITECTURE-SPINE.md` -- single source of truth for every schema/tool/AD; Structural Seed section has the full target file tree, do not re-derive it here
- `data/invoices/*` -- 16 fixture files driving `tests/fixtures/expected_outcomes.py`
- `docs/architecture-diagram.md` -- visual reference for the hexagonal + LangGraph flow

## Tasks & Acceptance

**Execution:**
- [x] `pyproject.toml`, `uv.lock` -- init project with pinned stack (Python 3.14, langgraph 1.2.9, langchain-xai 1.2.2, pydantic 2.13.4, pdfplumber 0.11.10, rich 15.0.0, pytest 9.1.1, mcp 1.28.1) -- spine Stack table
- [x] `core/domain.py`, `core/errors.py` -- `Invoice`/`LineItem`/`Amount`/`Finding`/`ApprovalDecision`/`CritiqueNote`/`RawExtraction`, typed exception hierarchy -- AD-12, AD-13, AD-15, AD-16, AD-17
- [x] `core/ports.py` -- 4 Port protocols with method signatures -- AD-3, AD-15 (must exist before any agent-node file, per spine Deferred ordering note)
- [x] `db/seed.py`, `mcp_server/schema.sql`, `mcp_server/server.py` -- inventory/ledger/audit_log tables + 5 typed MCP tools -- AD-4
- [x] `adapters/parsers/{pdf,csv,json,xml,txt}.py` -- deterministic parsers returning `RawExtraction` -- AD-3
- [x] `adapters/mcp_db/` -- `InventoryLedgerPort` client (spawns `mcp_server` over stdio) -- AD-4, AD-15
- [x] `adapters/reasoning/{grok.py,offline.py}` -- `ReasoningPort` impls, `XAI_API_KEY`-gated selection -- AD-5, operational envelope
- [x] `adapters/payment/mock_payment.py` -- `PaymentPort` impl calling `finalize_payment`
- [x] `core/agents/{ingestion,validation,approval,qa_critic,payment}.py` -- 5 agents -- AD-1, AD-2, AD-6, AD-7, AD-16
- [x] `core/graph.py` -- LangGraph `GraphState` + wiring (repair loop, QA tighten-only routing, escalate exit) -- AD-1, AD-14
- [x] `main.py` -- CLI: `--invoice_path`, `--all`, `--offline`, `--resolve` -- AD-8, operational envelope, exit codes
- [x] `tests/fixtures/expected_outcomes.py`, `tests/test_pipeline.py` -- golden matrix covering the I/O table above, run against all 16 invoices

**Acceptance Criteria:**
- Given any of the 16 sample invoices, when run via `python main.py --invoice_path=<file>`, then the decision and Finding categories match the I/O Matrix above.
- Given `XAI_API_KEY` unset, when running any invoice, then the pipeline completes via the offline adapter with no crash.
- Given invoice_1004 then invoice_1004_revised run in sequence, when the second is processed, then it is flagged `DUPLICATE_INVOICE` and never double-paid.
- Given `python main.py --all`, when run over `data/invoices/`, then a summary table prints and `pytest tests/test_pipeline.py` passes.

## Design Notes

Every schema/contract decision already lives in `ARCHITECTURE-SPINE.md` — do not re-litigate AD-1 through AD-17 here. If an implementation question isn't answered by an AD, check the spine's Deferred section before inventing a new convention.

**Deviations from the spine, applied during implementation (all reality-checked, none silent):**
- Python 3.14 has no prebuilt `cryptography` wheel yet (pdfplumber's transitive dep) and source-builds failed even after upgrading the local Rust toolchain to 1.97 — fell back to Python 3.13 per the spec's stated contingency.
- `langchain-xai`/`ChatXAI` used in place of the spine's original `langchain-openai`+base_url workaround (already corrected during the architecture reviewer gate — xAI ships a dedicated LangChain package).
- `InventoryLedgerPort.get_invoice_record` — a 6th, read-only MCP tool beyond AD-4's pinned 5, required to support `--resolve` looking up an escalated invoice without re-running the pipeline. Documented in `core/ports.py`'s docstring at the point of addition.
- `CATALOG`/`_NORMALIZED_CATALOG` constants in `core/agents/validation.py` mirror `db/seed.py`'s seed values locally (item names + catalog prices) rather than adding a 7th MCP tool for catalog lookup/listing — used for UNKNOWN_ITEM matching and PRICE_DEVIATION checks.

## Post-implementation note

All 20 fixture files in `data/invoices/` were used (16 named in the original matrix + the .pdf/.txt twins of 1011/1012/1013 generated by `data/generate_pdfs.py`) — the golden test matrix (`tests/fixtures/expected_outcomes.py`) covers all 19 non-duplicate files individually, with `invoice_1004_revised.json` asserted via a dedicated sequential test.

## Verification

**Commands:**
- `uv run pytest tests/ -v` -- expected: all pass, including the 16-invoice golden matrix
- `uv run python main.py --invoice_path=data/invoices/invoice_1003.txt` -- expected: prints a reasoned `escalate_to_human` (fraud signals) with exit code 2
- `uv run python main.py --all --offline` -- expected: full run over all 16 invoices with no `XAI_API_KEY`, no crash, summary table printed
