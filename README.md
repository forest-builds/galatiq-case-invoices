# Galatiq Case: Invoice Processing Automation

## Submission

Below you can find **Forest Coon's Galatiq case assessment.** My goal was to demonstrate not only how a multi-agent system can solve the core problem of handling messy invoices, but also how advanced agentic coding techniques, paired with a strong understanding of the business problem, can produce a customer-ready solution within a short period of time.

The prototype runs locally without an API key and supports multiple invoice formats, batch processing, human-in-the-loop checkpoints and resolutions, an audit trail, CLI-only verification, a minimal React frontend paired with a FastAPI backend, and segregation of duties, including independent checks of facts, approvals, QA/QC, and decision alignment before an invoice is paid or rejected.

The original assignment brief is preserved below.

## Key Commands

```bash
make demo     # install, process all fixtures, show inbox and escalation report
make ui       # dashboard at http://localhost:8000
make check    # lint and test suite
```

Notes:
- Requires [`uv`](https://docs.astral.sh/uv/) and `make`; `uv` installs Python 3.13 and every dependency itself. No Node install needed — the web build is already committed.
- Run `make help` in terminal to explore individual commands.
- Set `XAI_API_KEY` to use Grok for targeted ingestion repair plus Approval/QA reasoning. If left empty, the same pipeline can be run with deterministic offline reasoning.
- Easiest way to set it: copy `.env.example` to `.env` and paste your key in — it's picked up automatically (CLI and `make ui` both), no need to `export` it in your shell. A real exported shell variable always wins if both are set.
- `make demo` specifically checks whether `XAI_API_KEY` is set in the shell environment (not just `.env`) to decide whether to pass `--offline`, so to see live Grok reasoning during `make demo` you need to `export XAI_API_KEY=...` in the shell rather than relying on `.env` alone; `.env` alone is sufficient for `make run` and `make ui`, which load it via dotenv inside the Python process.
- Tesseract is optional for scanned-PDF OCR.
- `make demo` batch outcomes can differ from the brief's own scenario table (e.g. an invoice predicted to "pass validation" may show as rejected) because inventory is consumed cumulatively across the run — see the Testing section for why fresh-vs-persistent DB state causes this.

## Architecture

**Pattern:**
- The prototype settled on a hexagonal design leveraging ports-and-adapters to maintain modularity and flexibility.
- The system keeps its core invoice logic separate from the tools it connects to.
- It can pull invoices from different sources, check inventory records, use either offline or online AI reasoning, and send payments without rewriting the workflow each time.
- That separation makes it easy to support six invoice formats or swap technologies without filling the codebase with one-off rules.

```mermaid
flowchart LR
    ING["Ingestion<br/>(deterministic parse;<br/>LLM-assisted repair only)"] --> VAL["Validation<br/>(all deterministic checks)"]
    VAL -->|"repair needed, max 2 attempts"| ING
    VAL -->|"findings ready"| APP["Approval<br/>(drafts decision + rationale)"]
    APP --> QA["QA / Critic<br/>(adversarial review,<br/>tighten-only, max 2 rounds)"]
    QA -->|"revise"| APP
    QA -->|"concur: approve"| PAY["Payment"]
    QA -->|"tighten"| REJ["Reject"] & ESC["Escalate to Human"]
```

See the [full technical architecture](docs/architecture-diagram.md) for ports, adapters, and infrastructure, or the [product flow](docs/product-flow.md) for the agent journey and end product.

**Agentic Setup:**
- While the case brief specified four stages, I wanted to add an additional agent to help safeguard outputs from the workflow.
- An approval decision should not trigger payment without a second check. Otherwise, the system recreates the original control weakness: one actor can review an invoice and move money without independent oversight.
- Before any payment is released, a **QA / Critic agent** reviews the proposed decision against the invoice and validation results. It can flag additional concerns, escalate the invoice, reject it, or return it for revision, but it cannot weaken an existing control. This creates a natural layer of quality control.

**Drawing lines between deterministic and agentic outputs:**
1. Every fact, including inventory levels, invoice totals, duplicate detection, and repeated line-item quantities are calculated directly by the system. AI is not used to determine these facts.
2. AI is used only where judgment is required, including reviewing the verified facts, assessing whether the proposed decision is reasonable, and evaluating whether the explanation is well supported.
3. The workflow does not depend on a single AI provider. If Grok is unavailable, the system continues using predefined business rules, and the fallback is recorded in the audit log.
4. Invoice extraction follows the same approach. The system first uses standard document-processing methods to capture fields such as dates, quantities, and dollar amounts. AI is used only when a specific field cannot be resolved, and only to interpret that individual field—not to freely reinterpret the entire invoice.

**Unrecognized formats fail safely.**
The system identifies invoice types by inspecting the file itself, not relying only on its extension. For example, a file labeled `.txt` but containing PDF data is still processed as a PDF.

If a file cannot be recognized, it is quarantined rather than causing the entire batch to fail. The system still creates a result, marks it as a critical issue, and blocks payment until a human reviews it. This means one malformed file becomes an exception to investigate—not a pipeline failure at 2 a.m.

The system supports six formats: PDF, CSV, JSON, TXT, XML, and Excel. The case brief required four.

**Database access is handled through a purpose-built MCP server:**
1. All interactions with the inventory database, invoice ledger, and audit log go through a small local MCP server rather than allowing agents to execute database queries directly. This gives the agents controlled access to specific tools instead of unrestricted access to the underlying data.
2. I evaluated existing SQLite MCP servers (https://hub.docker.com/mcp/server/database-server/overview + https://hub.docker.com/mcp/server/sqlite-mcp-server/overview), but the available options introduced unnecessary security, infrastructure, or compatibility concerns. Some exposed raw SQL, depended on Docker or internet access, used a different technology stack, or supported only read operations.
3. Instead, I built a minimal Python-based server with eight clearly defined tools. Every database operation uses parameterized queries, and agents are never allowed to submit arbitrary SQL. The result is a lightweight solution that works locally without Docker or network access while significantly limiting the database attack surface.

**Payments are protected against duplicate processing.**
- Every payment request includes the invoice number as a unique key. If the system retries a payment after a partial failure, the payment provider should return the original result rather than issuing a second transfer.
- The local database adds a second safeguard. When a payment is finalized, a single transaction checks whether the invoice has already been paid, records the payment, and updates inventory levels together.
- These two controls address both sides of the workflow: the external payment provider and the internal ledger. A database transaction alone cannot guarantee consistency across both systems, so a production payment adapter must use a provider that offers durable idempotency support.

**Currency is tracked explicitly rather than estimated:**
- One sample invoice is denominated in euros. Although the system could retrieve a live exchange rate, doing so would violate the case requirement that the solution operate without internet access.
- Instead, every monetary value includes both an amount and a currency. Any non-USD invoice is escalated for human review rather than converted using an outdated or invented exchange rate. The system clearly identifies the limitation instead of creating false precision.

## Testing

Run `make check` (or `uv run pytest tests/ -v`) for the lint and test suite. The tests cover:

- Exact decisions for the fixture matrix, including duplicate detection, inventory/math checks, approval plus QA / Critic policy, and human-resolution flows.
- Payment safety: double-payment refusal, provider idempotency, and the CRITICAL finding floor that prevents silent auto-approval.
- Fail-closed intake: content sniffing, malformed or unknown sources, unreadable PDFs, targeted repair loops, and adversarial CSV/JSON/XML inputs.
- Operational surfaces: inbox filtering, escalation reports, database paths, the CLI, and the web service.

The live Tesseract OCR test is optional and runs only when `tesseract` is available on `PATH`; mocked tests still cover the OCR parser path. Pytest uses fresh temporary databases, while `python main.py --all` uses the persistent runtime database, so batch outcomes can differ as inventory is consumed.

## Additional Capabilities

* **Broader edge-case handling:** The system handles several issues found in the sample data beyond the four primary evaluation scenarios, including inventory limits exceeded through repeated line items, OCR-corrupted characters, multiple CSV layouts, and invoice totals that do not reconcile.
* **Human escalation workflow:** Escalated invoices can be reviewed and resolved through `--resolve=<invoice_number> --decision=<approve|reject>`. The `--inbox` command shows invoices awaiting review, while `--escalation-report` summarizes pending and resolved cases, approval outcomes, and the most common reasons for escalation.
* **Traceable findings:** Every finding includes structured evidence showing the underlying values and conditions that triggered it. This allows both downstream systems and human reviewers to inspect the basis for a decision without relying only on generated explanations.
* **Operational reporting:** The CLI provides per-invoice results, structured findings, and a batch-level summary. A machine-readable JSON report is also generated for every invoice in `reports/`.
* **Architecture validation:** Before implementation, the design was reviewed for completeness, dependency compatibility, and potential integration conflicts. This surfaced several issues—including an undefined shared-state schema, an unpinned MCP contract, and conflicting schema requirements—which were resolved before development.
* **Expanded and resilient file support:** Invoice formats are identified using file contents and structure rather than extension alone. Unrecognized files are quarantined for review instead of interrupting the batch. The system also supports Excel files in addition to PDF, CSV, JSON, TXT, and XML.
* **Targeted AI-assisted repair:** When deterministic parsing cannot resolve a field, Validation identifies the specific issue and allows Ingestion one targeted AI-assisted repair attempt. The system does not send the entire document back for unrestricted reprocessing and falls back safely if the field remains unresolved.
* **Web interface:** In addition to the required CLI, the project includes a FastAPI and React interface accessible through `make ui`. It provides invoice and ledger status, pipeline traces, findings, approval rationale, QA feedback, repair and revision activity, a review inbox, and escalation reporting. The interface uses the same underlying workflow and ports as the CLI rather than maintaining a separate implementation.

## Build Methodology

I leveraged a structured, spec-driven workflow (BMAD) end-to-end, and the full decision trail is committed in [`_bmad-output/`](_bmad-output/). The resulting artifacts are available here:

- **[Architecture spine](_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/ARCHITECTURE-SPINE.md)** — the invariants everything was built from.
- **[Adversarial review](_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/reviews/review-adversarial.md)** · **[rubric](_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/reviews/review-rubric.md)** · **[version verification](_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/reviews/review-versions.md)** — the three pre-code review passes and the gaps they caught.
- **[Implementation spec](_bmad-output/implementation-artifacts/spec-invoice-pipeline.md)** — the machine contract the build was driven from.
- **[Brainstorming session](_bmad-output/brainstorming/brainstorm-agent-architecture-2026-07-10/)** — where the five-agent shape came from.

(The BMAD framework itself is installed locally (https://github.com/bmad-code-org/bmad-method) but is git-ignored — only the artifacts it produced are checked in.)

## Observability

Every run writes structured, machine-parseable JSON lines to `logs/pipeline.jsonl` (one object per event: timestamp, level, logger, message) alongside the human-readable Rich console output — `tail -f logs/pipeline.jsonl | jq` works. That's separate from the `audit_log` table, which is the business-level audit trail (decisions, rationale, payment finalization, reasoning fallbacks), not a log stream. Combined with `--inbox` and `--escalation-report`, you can answer "what's pending," "what happened," and "why" without opening a database client.

Concise production gaps and their triggers live in [`docs/prod-notes.md`](docs/prod-notes.md).

## Known Limitations

* **Exact item matching:** Item names are normalized for capitalization, whitespace, and punctuation but are not matched using fuzzy logic. This is sufficient for the provided data but would need to be expanded for noisier OCR output or inconsistent product naming.
* **Audit-log integrity:** The audit log is append-only but is not cryptographically tamper-evident.
* **LLM observability:** The prototype does not include a dedicated LLM observability platform such as Langfuse. Structured application logs and the business audit trail provide sufficient visibility at the current scale. A dedicated platform would become more useful as call volume, model costs, prompt versions, and evaluation requirements grow.
* **Local database:** SQLite was selected for the local prototype because it meets the case requirements without introducing additional infrastructure. A production deployment with higher concurrency, multiple workers, or stronger availability requirements would likely require a production-grade database such as PostgreSQL.
* **Web interface:** The optional web interface uses the same workflow, ports, and domain logic as the CLI. It is a thin interface layer rather than a separate implementation of the invoice pipeline.

## Productionization Roadmap

The next production investments would be driven by usage, scale, and control requirements:
* **Per-task model routing with LiteLLM:** All AI-assisted reasoning currently uses the same Grok model, although the tasks have different cost, latency, and quality requirements. Interpreting one ambiguous invoice field is lower risk than reviewing a decision that may authorize payment.
  - A routing layer behind `ReasoningPort` could direct lower-risk tasks to faster, lower-cost models and higher-stakes approval and QA tasks to stronger models. It could also provide fallback to a second AI provider if Grok is unavailable, in addition to the system's existing deterministic fallback.
  - This was not added to the prototype because only one AI provider is currently required and there is not yet usage data showing where model cost or latency creates a meaningful constraint. The existing `ReasoningPort` boundary allows routing to be added without changing the agent workflow.
* **Cryptographic audit integrity:** Add hash chaining or external anchoring if the audit trail must provide evidence of tampering rather than protection against accidental modification alone.
* **Expanded LLM observability:** Add centralized tracing, model-cost monitoring, prompt-version tracking, and evaluation tooling once AI call volume and operational complexity justify the additional platform.

The condensed production plan is available in [`docs/prod-notes.md`](docs/prod-notes.md).

## End of Submission

*The original assignment brief follows, unedited, for reference.*

## Background

Acme Corp is a PE-backed manufacturing firm losing **$2M/year** on manual invoice processing. Invoices arrive via email as PDFs in messy formats with frequent errors. Staff manually extract data, validate against a legacy inventory database (inconsistent), obtain VP approval (via email chains), and process payment (via a banking API).

**Current pain points:**
- 30% error rate
- 5-day processing delays
- Frustrated stakeholders

## Objective

Build a **multi-agent system** that automates the end-to-end invoice processing workflow. The system must run as a working prototype — not just designs or slides.

## Workflow

The system should handle four stages:

1. **Ingestion** — Extract structured data from invoice documents (PDFs, text files). Fields include: Vendor, Amount, Items (with quantities), and Due Date. Expect unstructured text, typos, missing data, and potentially fraudulent entries.

2. **Validation** — Verify extracted data against a mock inventory database (SQLite). Flag mismatches such as quantity exceeding available stock or items not found in inventory.

3. **Approval** — Simulate VP-level review with rule-based decision-making (e.g., invoices over $10K require additional scrutiny). The agent should reason through approval/rejection with a reflection or critique loop.

4. **Payment** — If approved, call a mock payment function. If rejected, log the rejection with reasoning.

## Technical Requirements

- **LLM Integration**: Use xAI's Grok as the core reasoning engine (via the xAI API at https://grok.x.ai). Other models are acceptable if you don't have an API key.
- **Multi-Agent Orchestration**: Use a framework such as LangGraph, CrewAI, AutoGen, or a custom solution.
- **Agent Capabilities**: Function calling / tool use, structured outputs, and self-correction loops.
- **Runtime**: Assume no internet for external APIs — simulate everything locally.
- **Tech Stack**: Python (preferred), with libraries like `langchain`, `crewai`, `autogen`, `pdfplumber`, `PyMuPDF`, etc. Run locally — no cloud deployment.

## Provided Resources

### Mock Invoice Data

Sample invoices are provided in the `data/invoices/` directory in various formats (PDF, CSV, JSON, TXT). Use these as inputs for testing. The data intentionally includes a mix of clean entries and problematic ones — identifying and handling issues is part of the challenge.

### Mock Inventory Database (Required Setup)

**Note: this step is now automatic.** `backend/db/seed.py` is the single source of truth for schema + seed data (it also adds a `unit_price` column plus the `invoice_ledger`/`audit_log` tables), and `main.py` / the MCP server call it on first run whenever `inventory.db` doesn't exist yet — nothing to run by hand. The snippet below is the brief's original starter code, kept for reference; running it manually against an already-seeded DB will fail (`UNIQUE constraint failed`) since it isn't idempotent like the real seed script.

Before running the system, you **must** create a local SQLite database that the validation agent will check invoices against. The sample invoices in `data/invoices/` reference specific items and quantities — your database needs to contain matching inventory records so the validation stage can flag mismatches, out-of-stock items, and unknown products.

Below is a starter schema and seed data that covers the core items referenced across the provided invoices:

```python
import sqlite3

conn = sqlite3.connect('inventory.db')  # Persist to file so all agents can access it
cursor = conn.cursor()

cursor.execute('CREATE TABLE IF NOT EXISTS inventory (item TEXT PRIMARY KEY, stock INTEGER)')
cursor.execute("""
    INSERT INTO inventory VALUES
    ('WidgetA', 15),
    ('WidgetB', 10),
    ('GadgetX', 5),
    ('FakeItem', 0)
""")
conn.commit()
```

**Why this matters:** The sample invoices are designed to test your validation logic against this database. For example:

| Scenario | Invoice | What should happen |
|---|---|---|
| Normal order within stock | INV-1001, INV-1004, INV-1006 | Items found, quantities valid — passes validation |
| Quantity exceeds stock | INV-1002 (requests 20× GadgetX, only 5 in stock) | Flagged as stock mismatch |
| Fraudulent / zero-stock item | INV-1003 (references FakeItem, 0 stock) | Flagged as out of stock or suspicious |
| Item not in database at all | INV-1008 (SuperGizmo, MegaSprocket), INV-1016 (WidgetC) | Flagged as unknown item |
| Invalid data | INV-1009 (negative quantity) | Flagged as data integrity issue |

You may extend the seed data with additional items or columns (e.g., unit price, category) to support richer validation — the above is the minimum needed to exercise the provided test invoices. If you want your system to also validate pricing or vendor information, consider adding tables for those as well.

### Mock Payment API

```python
def mock_payment(vendor, amount):
    print(f"Paid {amount} to {vendor}")
    return {"status": "success"}
```

### Grok API Setup

```python
from xai import Grok

client = Grok(api_key="your_key")
response = client.chat.completions.create(
    model="grok-3",
    messages=[{"role": "user", "content": "Reason about this..."}]
)
```

## Running the System

The system should be executable from the command line:

```bash
python main.py --invoice_path=data/invoices/invoice1.txt
```

Output should include structured logs and results.

## Evaluation Criteria

- **Functionality** — Does the system work end-to-end?
- **Code Quality** — Clean, testable, well-structured code with error handling and observability
- **Agentic Sophistication** — LLM integration, multi-agent flow, tool use, self-correction loops
- **Shipping Mindset** — Valuable MVP delivered under ambiguity; scope ruthlessly cut where needed
- **Presentation** — Clear translation of technical decisions to business impact
- **Above/Beyond** - Have you made it your own? Implemented additional features that make the solution feel great? Expanded assumptions? Added to test cases?
- **UI/UX** - Users will understand and enjoy using this system.

## Submission

Submit your solution as a link to a public GitHub repository — GitHub only (github.com).
