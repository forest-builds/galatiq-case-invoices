# Architecture: Hexagonal Core + LangGraph Orchestration

This is the technical source of truth for the implemented system. For the shorter, outcome-focused view, see [product-flow.md](product-flow.md).

```mermaid
flowchart TB
    USER["Operator / reviewer"]
    CLI["CLI entry: main.py<br/>--invoice_path · --all · --offline · --resolve"]

    subgraph Core["backend/core/ — hexagonal application core"]
        direction TB
        DOM["Domain and graph state<br/>Invoice · LineItem · Finding · ApprovalDecision"]

        subgraph Graph["LangGraph StateGraph — five agent nodes"]
            direction LR
            ING["Ingestion<br/>parse + targeted repair"] --> VAL["Validation<br/>deterministic checks"]
            VAL -->|"repairable field, max 2"| ING
            VAL -->|"findings ready"| APP["Approval<br/>draft decision"]
            APP --> QA["QA / Critic<br/>tighten-only review"]
            QA -->|"revise, max 2"| APP
            QA -->|"approve · reject · escalate"| FIN["Finalize / Payment<br/>record terminal outcome"]
        end

        Graph -.reads / writes.-> DOM
    end

    subgraph Ports["backend/core/ports.py — boundaries owned by the core"]
        SOURCE[["InvoiceSourcePort"]]
        LEDGER[["InventoryLedgerPort"]]
        REASON[["ReasoningPort"]]
        PAYMENT[["PaymentPort<br/>invoice # = idempotency key"]]
    end

    subgraph Adapters["backend/adapters/ — swappable implementations"]
        PARSERS["Format routing + parsers<br/>PDF / OCR · CSV · JSON · XML · TXT · XLSX"]
        MCPCLIENT["MCP ledger client<br/>sync-to-async bridge"]
        GROK["Grok reasoning adapter"]
        OFFLINE["Deterministic offline reasoning"]
        MOCKPAY["Idempotent mock payment adapter<br/>deduplicates retries by invoice #"]
    end

    subgraph Infrastructure["Local and external infrastructure"]
        FILES[("data/invoices/<br/>sample inputs")]
        TESS["Tesseract<br/>optional OCR binary"]
        MCPSERVER["backend/mcp_server/<br/>local stdio tool server"]
        SEED["backend/db/seed.py<br/>schema + inventory seed"]
        SQLITE[("inventory.db<br/>inventory · ledger · audit log")]
        XAI["xAI Grok API<br/>optional online service"]
    end

    subgraph Outputs["Operator-visible outputs"]
        TERMINAL["Rich terminal result<br/>decision · findings · batch summary"]
        REPORTS[("reports/*.json")]
        HUMAN["Human review<br/>later --resolve approve/reject"]
    end

    USER --> CLI
    CLI --> Graph

    ING -.uses.-> SOURCE
    ING -.targeted repair.-> REASON
    VAL -.uses.-> LEDGER
    APP -.uses.-> REASON
    APP -.audit fallback.-> LEDGER
    QA -.uses.-> REASON
    QA -.audit fallback.-> LEDGER
    FIN -.uses.-> LEDGER
    FIN -.->|"approved: invoice # + payment details"| PAYMENT

    SOURCE --> PARSERS --> FILES
    PARSERS -.scanned PDF.-> TESS
    LEDGER --> MCPCLIENT -->|"stdio tools"| MCPSERVER
    MCPSERVER --> SQLITE
    SEED --> SQLITE
    REASON --> GROK --> XAI
    REASON --> OFFLINE
    PAYMENT --> MOCKPAY

    CLI --> TERMINAL
    CLI --> REPORTS
    FIN -->|"escalated snapshot"| HUMAN
    HUMAN -->|"separate CLI invocation"| CLI
```

## Repository Map

| Path | Responsibility |
|---|---|
| `main.py` | Public CLI compatibility shim. |
| `backend/main.py` | Composition root implementation; selects adapters, runs invoices, writes reports, and handles human resolution. |
| `backend/core/` | Domain models, ports, five agent nodes, and LangGraph orchestration. Contains business behavior without direct infrastructure access. |
| `backend/adapters/` | Invoice parsers, Grok/offline reasoning, MCP database client, and mock payment implementations. |
| `backend/mcp_server/` | Local stdio MCP server exposing eight typed inventory, ledger, and audit tools. It is the runtime database boundary. |
| `backend/db/` | Idempotent SQLite schema and seed data used by the MCP server. |
| `frontend/` | FastAPI web driving adapter plus React UI. |
| `data/invoices/` | Versioned input fixtures in the formats the ingestion adapter must handle. |
| `tests/` | Pipeline, policy, parser, MCP, repair-loop, idempotency, and OCR verification. |
| `docs/` | Evaluator-facing architecture, product flow, and short production notes. Working memory lives in `vault/`. |
| `reports/` | Generated per-invoice JSON results; runtime output, not source code. |
| `_bmad-output/` | Planning and implementation artifacts; design history, not application runtime. |
| `pyproject.toml` / `uv.lock` | Python dependencies, tool configuration, and reproducible environment lock. |

## Boundary Rules

- Core agent nodes call ports; they do not import parsers, SQLite, MCP, Grok, Tesseract, or payment implementations.
- Validation computes factual findings deterministically. Grok is limited to targeted ingestion repair and Approval/QA reasoning, with deterministic fallback.
- The MCP server is the only runtime component that opens `inventory.db`; `backend/db/seed.py` owns schema creation and seed data.
- Payment idempotency has two layers: `PaymentPort` requires provider-side deduplication by invoice number, while the MCP transaction atomically marks the ledger paid and decrements inventory. This makes retries safe if either side completes before the other.
- Escalation ends the current graph run. A human later resolves it through a separate `main.py --resolve` invocation.
- Tesseract is optional. If native PDF text and OCR are unavailable, the parser marks the source unreadable and the pipeline fails closed.
