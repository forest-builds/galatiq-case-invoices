---
name: 'Galatiq Invoice-Processing Multi-Agent Prototype'
type: architecture-spine
purpose: build-substrate
altitude: feature
paradigm: hexagonal (ports-and-adapters)
scope: 'Galatiq invoice-processing multi-agent prototype (Ingestion, Validation, Approval, QA/Critic, Payment)'
status: final
created: '2026-07-10'
updated: '2026-07-10'
binds: []
sources: ["docs/architecture-diagram.md", "_bmad-output/brainstorming/brainstorm-agent-architecture-2026-07-10/brainstorm-intent.md"]
companions: []
---

# Architecture Spine — Galatiq Invoice-Processing Multi-Agent Prototype

## Design Paradigm

**Hexagonal / Ports-and-Adapters.**

- **Core** (`core/`) — the Invoice domain model plus validation/approval policy, and the LangGraph `StateGraph` that sequences the five agents. The graph is the application service: it orchestrates the domain through Ports and never touches I/O directly. Lives in `core/domain.py`, `core/graph.py`, `core/ports.py`, `core/agents/{ingestion,validation,approval,qa_critic,payment}.py`.
- **Ports** (defined in `core/ports.py`) — the interfaces the core depends on:
  - `InvoiceSourcePort` — read raw invoice files
  - `InventoryLedgerPort` — inventory / invoice-ledger / audit-log access
  - `ReasoningPort` — LLM or rules-based reasoning
  - `PaymentPort` — payment execution
- **Adapters** (`adapters/`) — swappable implementations, the only layer allowed to touch External resources:
  - `adapters/parsers/{pdf,csv,json,xml,txt}.py` implement `InvoiceSourcePort`
  - `adapters/mcp_db/` implements `InventoryLedgerPort` via the custom MCP tool server + client
  - `adapters/reasoning/{grok.py,offline.py}` implement `ReasoningPort`
  - `adapters/payment/mock_payment.py` implements `PaymentPort`

## Invariants & Rules

### AD-1 — LangGraph as orchestration framework [ADOPTED]

- **Binds:** all
- **Prevents:** ad-hoc control flow or a second orchestration mechanism competing with the graph
- **Rule:** All agent sequencing, branching, and looping is expressed as a LangGraph `StateGraph`. It is the application service inside the hexagonal core, not a separate layer.

### AD-2 — Five stage-agents including QA/Critic [ADOPTED]

- **Binds:** `core/agents/*`, `core/graph.py`
- **Prevents:** collapsing critique into Approval, or treating QA as optional
- **Rule:** The pipeline has exactly five agents — Ingestion, Validation, Approval, QA/Critic, Payment. QA/Critic is a dedicated LangGraph node between Approval and Payment with its own system prompt; it adversarially reviews Approval's draft decision + rationale against the Findings list, mirroring maker-checker segregation of duties at the agent layer (parallel to the invoice-ledger fix at the human-process layer).

### AD-3 — Ingestion is deterministic parsing + agent verification, not agent-driven extraction [ADOPTED]

- **Binds:** `core/agents/ingestion.py`, `adapters/parsers/*`
- **Prevents:** free-form LLM extraction of structured fields from raw invoice files
- **Rule:** Parsing (PDF/CSV/JSON/XML/TXT → structured fields) is deterministic code. The agent layer verifies/repairs the deterministic output; it does not perform extraction from scratch. The exact interface is `InvoiceSourcePort.parse(path: str) -> RawExtraction`, where `RawExtraction` is a named intermediate Pydantic model (raw field bag, not yet validated as a complete `Invoice`) — parser adapters never construct `Invoice` directly. The Ingestion agent maps `RawExtraction` into a complete `Invoice` plus `raw_extraction_notes`.

### AD-4 — All DB access goes through a custom local MCP tool server [ADOPTED, SUPERSEDES earlier third-party reference]

- **Binds:** `adapters/mcp_db/`, `mcp_server/`, `core/agents/*`
- **Prevents:** raw `sqlite3` calls from agent/core code; use of a third-party MCP SQLite server
- **Rule:** No code outside `adapters/mcp_db/` and `mcp_server/` touches the database. The server is a minimal custom implementation (official Python `mcp` SDK, stdio transport) exposing exactly 5 typed, parameterized tools — zero raw-SQL/injection surface, zero Docker, zero network dependency:
  - `check_stock(item_name: str, quantity: int) -> CheckStockResult{in_stock: bool, available_qty: int}` — single-item; Validation loops over line items.
  - `is_duplicate_invoice(invoice_number: str) -> bool`
  - `record_decision(invoice_number: str, decision: Literal["approve","reject","escalate_to_human"], rationale: str, round: int) -> None` — called exactly once, after the QA loop terminates (not per draft).
  - `finalize_payment(invoice_number: str, line_items: list[dict]) -> PaymentResult{paid: bool, reason: str | None}` — a single atomic server-side operation: checks not-already-paid, marks paid, and decrements stock for every line item in one transaction. Replaces separate `mark_paid`/`decrement_stock` calls so payment atomicity is the server's responsibility, not an ordering choice made by the client.
  - `append_audit_log(invoice_number: str, event: str, detail: str) -> None`
  (Superseded an earlier plan to reuse a third-party SQLite MCP server — ruled out because Anthropic's reference SQLite MCP server was archived with a disclosed, unpatched SQL-injection vulnerability, and community alternatives are Node/Go-based, SSE-transport, or read-only.)

### AD-5 — All arithmetic runs through deterministic tool functions [ADOPTED]

- **Binds:** `core/agents/validation.py`, `core/agents/approval.py`, `core/agents/qa_critic.py`
- **Prevents:** LLM-computed line totals, tax, or stock aggregation
- **Rule:** Line totals, tax, and stock aggregation are always computed by deterministic tool functions. Agents reason over the results; they never compute math themselves.

### AD-6 — Self-correction loops in Validation and Approval [ADOPTED]

- **Binds:** `core/agents/validation.py`, `core/agents/approval.py`, `core/graph.py`
- **Prevents:** single-shot extraction/decision with no repair path
- **Rule:** Validation loops back to Ingestion (via `GraphState.ingestion_repair_count`, capped at 2 rounds) only when a *required* field is structurally unparseable — `vendor_parsed`, `due_date_parsed`, or a line item's `matched_item`/`quantity`/`unit_price` is `None` on data that should have been extractable. Anything else (negative quantity, unknown item, data-integrity oddities) becomes a Finding directly and never triggers a loop-back — that boundary is Validation's to enforce. Approval follows a draft-then-critique pattern (critiqued by QA, see AD-7), carrying a structured critique payload per AD-16.

### AD-7 — QA/Critic authority is monotonic-tightening only [ADOPTED]

- **Binds:** `core/agents/qa_critic.py`, `core/graph.py`
- **Prevents:** QA loosening a decision (e.g. reject/escalate → approve); unbounded QA↔Approval bounce
- **Rule:** QA can move `approve → escalate`, `escalate → reject`, or bounce the decision back to Approval for revision, capped at 2 rounds (mirrors the Ingestion repair-loop cap). QA can never loosen a decision. Code-enforced floor beneath all agent judgment: a CRITICAL finding can never result in silent auto-approve. If the 2-round cap is reached without QA concurrence, the pipeline forces `escalate_to_human` unconditionally, regardless of Approval's or QA's last state — consistent with the CRITICAL-finding floor, and because unresolved maker-checker disagreement on a financial decision must default to human judgment, never to whichever side ran out of rounds first.

### AD-8 — Approval has three first-class outcomes [ADOPTED]

- **Binds:** `core/agents/approval.py`
- **Prevents:** treating human escalation as an error fallback
- **Rule:** Approval decisions are exactly one of `approve` / `reject` / `escalate_to_human`. `escalate_to_human` is a first-class outcome, not an error path. Mechanically, it is a **terminal state for that CLI invocation** — the pipeline calls `record_decision(..., decision="escalate_to_human", ...)` and `append_audit_log(...)`, prints the rationale, and the process exits with a distinct exit code (2). There is no in-process blocking prompt and no automatic resumption. A human resolves it later via a separate CLI invocation, `python main.py --resolve=<invoice_number> --decision=<approve|reject>`, which re-enters the graph directly at the Payment node (or the rejection path) with the human's decision — it does not re-run Approval or QA.

### AD-9 — Invoice ledger enforces segregation of duties and payment idempotency [ADOPTED]

- **Binds:** `adapters/mcp_db/`, `mcp_server/`, `core/agents/payment.py`
- **Prevents:** the same invoice being paid twice; a single actor/agent both approving and paying
- **Rule:** The invoice ledger (via `invoice_number` as its key) rejects a second payment attempt against an already-paid invoice number, enforced inside the single atomic `finalize_payment` MCP tool call (AD-4) rather than via separate client-ordered calls. Payment authority is structurally separated from Approval authority.

### AD-10 — Currency is never converted; non-USD forces escalation [ADOPTED]

- **Binds:** `core/domain.py`, `core/agents/validation.py`
- **Prevents:** any live or offline currency conversion; silent handling of non-USD invoices
- **Rule:** `Amount` is always `{value, currency}`. No conversion is attempted anywhere (both a live currency-MCP lookup and a pinned local FX table were rejected, to stay compliant with the "no internet, simulate everything locally" runtime assumption — the evaluated `currency-mcp` package requires a live Frankfurter API call at runtime). Any non-USD invoice is a Validation `CURRENCY_MISMATCH` finding that forces `escalate_to_human`.

### AD-11 — Domain model always keeps raw + parsed fields [ADOPTED]

- **Binds:** `core/domain.py`, `core/agents/ingestion.py`, `core/agents/validation.py`
- **Prevents:** Ingestion silently dropping, guessing, or rejecting a malformed field
- **Rule:** Every field that can be ambiguous carries both a raw and a parsed representation (e.g. `raw_due_date` + `parsed_due_date`, `raw_name` + `matched_item`). Ingestion always produces a complete `Invoice` object plus `raw_extraction_notes`; only Validation is allowed to turn "weird" into a Finding.

### AD-12 — Canonical Invoice schema is fixed and minimal [ADOPTED]

- **Binds:** `core/domain.py`, `adapters/parsers/*`, `db/schema.sql`
- **Prevents:** schema sprawl; a live ORM mapping of in-memory domain objects into SQLite
- **Rule:** The canonical `Invoice` Pydantic model has exactly these fields — no others:
  `Invoice{invoice_number: str, vendor_raw: str, vendor_parsed: str | None, amount: Amount, due_date_raw: str, due_date_parsed: date | None, currency: str, line_items: list[LineItem], raw_extraction_notes: list[str]}`
  `LineItem{raw_name: str, matched_item: str | None, quantity: int, unit_price: Amount, line_amount: Amount | None}`
  `Amount{value: Decimal, currency: str}` — every monetary field in the system is typed `Amount`; there are zero bare-numeric monetary fields anywhere in `domain.py`.
  This is the README's 4 required fields plus `invoice_number`, `unit_price`, and `currency` (each justified by an already-adopted Must) — the raw/parsed doubling from AD-11 is not counted as "additional fields," it's the required representation of the fields above.
  SQLite (via the MCP port) holds only cross-run state — `inventory`, `invoice_ledger`, `audit_log` — never a live ORM mapping of in-memory `Invoice`/`LineItem` objects.

### AD-13 — Findings model is fixed and deterministic-only [ADOPTED]

- **Binds:** `core/domain.py`, `core/agents/validation.py`, `core/agents/approval.py`, `core/agents/qa_critic.py`
- **Prevents:** LLM-generated findings; free-form finding shapes
- **Rule:** A Finding is always `{category, severity, message, raw_evidence}`. `severity` ∈ `{INFO, WARNING, CRITICAL}`. `category` ∈ `{UNKNOWN_ITEM, STOCK_EXCEEDED, DUPLICATE_INVOICE, DATA_INTEGRITY, MATH_MISMATCH, CURRENCY_MISMATCH, FRAUD_SIGNAL, PRICE_DEVIATION}`. Findings are produced only by deterministic validation tools — Approval and QA agents reason over the finding list, they never generate findings themselves. `raw_evidence` is typed `dict[str, Any]` (structured, e.g. `{"line_index": 2, "field": "unit_price", "expected": 10.0, "actual": 12.5}`), never a bare string — so QA/Approval code can branch on specific values rather than re-parsing prose. `GraphState.findings` is write-once by Validation; QA reasons over the existing list and may reference it in a `CritiqueNote` (AD-16) but never appends new `Finding`s itself — new fact-finding is Validation's job alone.

### AD-14 — LangGraph shared state schema is fixed

- **Binds:** `core/graph.py`, `core/agents/*`
- **Prevents:** two agent-node builders independently inventing incompatible state keys
- **Rule:** The LangGraph `GraphState` is a single Pydantic/TypedDict model with exactly these fields: `invoice: Invoice | None`, `raw_extraction: RawExtraction | None`, `findings: list[Finding]`, `approval_decision: ApprovalDecision | None`, `critique_note: CritiqueNote | None`, `ingestion_repair_count: int`, `qa_revision_count: int`, `stage: Literal["ingestion","validation","approval","qa_critic","payment","rejected","escalated","paid"]`. Only the node that owns a given stage writes to its corresponding fields (e.g. only the QA node increments `qa_revision_count`).

### AD-15 — Ports signal failure via typed exceptions, never sentinel returns

- **Binds:** `core/ports.py`, all `adapters/*`
- **Prevents:** one adapter returning `None`/`{"ok": False}` while another raises, breaking any core code written against the other convention
- **Rule:** Every Port method that can fail raises a typed exception from a shared `core/errors.py` hierarchy (e.g. `AlreadyPaidError`, `ReasoningTimeoutError`, `InvoiceSourceError`). No Port method returns a sentinel error value. Core code catches specific exception types at defined boundaries in `graph.py`.

### AD-16 — Revision loops carry a structured critique payload, not a bare retry signal

- **Binds:** `core/agents/qa_critic.py`, `core/agents/approval.py`, `core/agents/validation.py`, `core/agents/ingestion.py`, `core/domain.py`
- **Prevents:** a revision loop that re-derives an identical draft because the reviewing agent's specific objection was never transmitted, burning the round cap with zero convergence
- **Rule:** On a QA→Approval bounce-back, QA writes `CritiqueNote{targeted_findings: list[Finding], required_change: str}` into `GraphState.critique_note`. Approval's revision pass takes this note as an explicit input and its new rationale must reference it. The Ingestion↔Validation repair loop follows the same principle at lower rigor: Validation's loop-back names the specific unparseable field(s) rather than a generic retry signal.

### AD-17 — ApprovalDecision is a fixed canonical entity

- **Binds:** `core/domain.py`, `core/agents/approval.py`, `core/agents/qa_critic.py`
- **Prevents:** the Approval and QA agents disagreeing on what fields a decision object carries
- **Rule:** `ApprovalDecision{decision: Literal["approve","reject","escalate_to_human"], rationale: str, round: int}` is a fixed Pydantic model. It is referenced by the Consistency Conventions table and stored in `GraphState.approval_decision`.

### Dependency direction

```mermaid
flowchart LR
    subgraph Core["Core (domain + LangGraph app service)"]
        DOM["Domain Model"]
        GRAPH["LangGraph StateGraph"]
    end

    subgraph Ports["Ports"]
        P1[["InvoiceSourcePort"]]
        P2[["InventoryLedgerPort"]]
        P3[["ReasoningPort"]]
        P4[["PaymentPort"]]
    end

    subgraph Adapters["Adapters"]
        AD1["Format Parsers"]
        AD2["MCP DB Client"]
        AD3["Grok / Offline Reasoning"]
        AD4["Mock Payment"]
    end

    subgraph External["External / Local Resources"]
        FILES[("data/invoices/*")]
        DB[("SQLite via MCP server")]
        GROK["xAI Grok API"]
    end

    Core --> Ports
    AD1 -.implements.-> P1
    AD2 -.implements.-> P2
    AD3 -.implements.-> P3
    AD4 -.implements.-> P4

    AD1 --> FILES
    AD2 --> DB
    AD3 --> GROK

    Core -.never depends on.-> Adapters
    Core -.never depends on.-> External
```

### Five-agent LangGraph flow

```mermaid
flowchart LR
    ING["Ingestion"] --> VAL["Validation"]
    VAL -->|"repair needed"| ING
    VAL -->|"findings ready"| APP["Approval<br/>drafts decision"]
    APP -->|"draft"| QA["QA / Critic<br/>tighten-only"]
    QA -->|"revise (max 2x)"| APP
    QA -->|"concur: approve"| PAY["Payment"]
    QA -->|"tighten to reject"| REJ["Reject"]
    QA -->|"tighten to escalate"| ESC["Escalate to Human"]
    ESC -.->|"separate CLI: --resolve"| PAY
```

## Consistency Conventions

| Concern | Convention |
| --- | --- |
| Naming (entities, files, interfaces, events) | Domain entities: `Invoice`, `LineItem`, `Finding`, `ApprovalDecision`. Ports named `<Noun>Port` (e.g. `InvoiceSourcePort`, `InventoryLedgerPort`, `ReasoningPort`, `PaymentPort`); adapters named by concrete tech (`grok.py`, `offline.py`, `mock_payment.py`). Agent modules named by stage, one file per agent under `core/agents/`. MCP tool functions are verb-first (`check_stock`, `is_duplicate_invoice`, `record_decision`, `finalize_payment`, `append_audit_log`). |
| Data & formats (ids, dates, error shapes, envelopes) | `invoice_number` is the canonical primary key for an invoice (drives ledger dedup and idempotent payment). Every ambiguous field keeps both a raw and a parsed form (`raw_X` + `parsed_X`/`matched_X`); Ingestion never drops or guesses a field. Money is always `{value, currency}` — never a bare numeric, never converted. Findings are always `{category, severity, message, raw_evidence}` with `severity` ∈ `{INFO, WARNING, CRITICAL}` and `category` ∈ `{UNKNOWN_ITEM, STOCK_EXCEEDED, DUPLICATE_INVOICE, DATA_INTEGRITY, MATH_MISMATCH, CURRENCY_MISMATCH, FRAUD_SIGNAL, PRICE_DEVIATION}`. |
| State & cross-cutting (mutation, errors, logging, config, auth) | All cross-run state (inventory, invoice_ledger, audit_log) lives only in SQLite behind the MCP server — never a live ORM mirror of in-memory domain objects. All DB writes are parameterized MCP tool calls, never raw SQL. All arithmetic goes through deterministic tool functions, never LLM computation. A CRITICAL finding can never be silently auto-approved (code-enforced floor). QA/Critic can only tighten decisions, never loosen them, capped at 2 revision rounds. Config is via `XAI_API_KEY` env var; its absence auto-triggers offline mode (no error). |
| CLI output & exit codes | Each invocation prints a `rich`-rendered per-invoice summary panel (decision, rationale, findings) and writes a JSON report alongside. Exit code maps to outcome: `0` = approve, `1` = reject, `2` = escalate_to_human, `3` = unhandled error. |
| Golden test matrix | `tests/fixtures/expected_outcomes.py` is `dict[invoice_filename: str, ExpectedOutcome{decision: Literal[...], must_findings: list[str]}]` — one entry per sample invoice, asserted by `test_pipeline.py`. |

## Stack

| Name | Version |
| --- | --- |
| Python | 3.14 (3.14.6) |
| langgraph | 1.2.9 |
| langchain-xai | 1.2.2 (ChatXAI against Grok models — the vendor-documented package, not a generic OpenAI-compatible workaround) |
| pydantic | 2.13.4 |
| pdfplumber | 0.11.10 |
| rich | 15.0.0 |
| pytest | 9.1.1 |
| mcp | 1.28.1 (official Python SDK, stdio transport; v1.x is the recommended production line — v2 is still beta) |

## Structural Seed

```text
galatiq-case-invoices/
  core/                          # domain + LangGraph application service — no I/O here
    domain.py                    # Invoice, LineItem, Finding, ApprovalDecision
    graph.py                     # LangGraph StateGraph wiring the 5 agents
    ports.py                     # InvoiceSourcePort, InventoryLedgerPort, ReasoningPort, PaymentPort
    agents/
      ingestion.py
      validation.py
      approval.py
      qa_critic.py
      payment.py
  adapters/                      # port implementations, only layer touching External resources
    parsers/                     # implement InvoiceSourcePort
      pdf.py
      csv.py
      json.py
      xml.py
      txt.py
    mcp_db/                      # implements InventoryLedgerPort via the custom MCP server + client
    reasoning/                   # implement ReasoningPort
      grok.py
      offline.py
    payment/
      mock_payment.py            # implements PaymentPort
  mcp_server/                    # the custom local MCP tool server
    server.py                    # 5 tool functions (check_stock, is_duplicate_invoice,
                                  #   record_decision, finalize_payment, append_audit_log)
    schema.sql
  db/
    seed.py
  tests/
    fixtures/
      expected_outcomes.py       # golden matrix
    test_pipeline.py
  data/invoices/                 # provided source data
  docs/
  main.py                        # CLI entry
```

**Operational envelope.** Single local process, single CLI invocation: `python main.py --invoice_path=... | --all | --offline`. Dependency management via Python 3.14 + `uv` (`pyproject.toml` + `uv.lock`). `XAI_API_KEY` env var configures the online Grok adapter; its absence auto-triggers the offline, rules-only `ReasoningPort` adapter rather than erroring. The custom MCP server is not a deployed service — it is spawned in-process as a subprocess over stdio by the `adapters/mcp_db/` client. No Docker, no background servers, no network calls except the optional Grok API call when online. Single environment (local dev only) — no staging/prod distinction.

## Deferred

- **Tamper-evident audit log** — Should-tier; deferred to build-time judgment, not required to satisfy the Must-path (append-only `audit_log` table via MCP is sufficient for this round).
- **Fuzzy OCR item-matching** — Should-tier; source data traps include fuzzy/corrupted item names (invoice 1012), but exact/simple matching is sufficient to clear the Must path within the time budget.
- **Langfuse/LiteLLM tracing** — not in scope this round; no observability requirement drives it yet.
- **Extra obscure-task agents** — beyond the 5 adopted agents (Ingestion, Validation, Approval, QA/Critic, Payment), no further specialized agents are in scope this round.
- **Postgres** — Won't this round; SQLite only, per the constraint entry, sufficient for a single-process local CLI prototype.
- **Web UI** — Won't this round; headless CLI only.
- **Offline/no-API-key mode as a polished feature** — the mechanism (auto-fallback to `offline.py`) is adopted (AD-4/operational envelope), but deeper offline-mode quality (e.g. matching Grok's judgment quality) is Should-tier and deferred to build-time judgment.
- **Currency-mismatch handling beyond escalation** — Should-tier; only the escalate-on-non-USD behavior (AD-10) is adopted, any richer currency handling is deferred.
- **Ingestion "repair" aggressiveness boundary** — AD-3/AD-6 establish that Ingestion repairs deterministic output without guessing, but the exact line between "correcting an OCR-garbled digit" and "guessing" is left to story-level judgment.
- **Logging format/destination** — `rich` is pinned for terminal output; log level, format, and how console output relates to `audit_log` entries is deferred to story level.
- **Port-before-agents build ordering** — `core/ports.py` must be authored (with the signatures now pinned by AD-3/AD-4/etc.) before any agent-node story starts, since multiple agents depend on the same Ports. This ordering constraint should carry into the epics/stories breakdown.

**Open questions:**

- The exact Grok model string to pin against `langchain-xai`'s `ChatXAI` is not yet verified at the time of this spine — worth double-checking `grok-3` is even current (there are indications requests were already being redirected to newer models as of mid-2026) via xAI's own model docs at build time, rather than trusting the README's example.
