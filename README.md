# Galatiq Case: Invoice Processing Automation

START OF WRITEUP 

**Galatiq Case Assessment**
**Submitted by:** Forest Coon
**Last Updated:** 7/12/26

Below is my implementation writeup for this assessment including problem framing, architecture, tradeoffs, and how to run it. The complete, unmodified assignment brief follows immediately after that divider.

## Overview

A working, tested prototype. `make build && make run-all` runs the full pipeline over every sample invoice with no API key required. 66 tests pass, including a golden-outcome matrix over all 20 non-duplicate fixture files (the 21st, a deliberate duplicate invoice number, is exercised by a dedicated test instead). The live Tesseract integration test skips when the optional system binary is unavailable.

The design choice I kept coming back to: this case isn't really "the extraction is messy," it's **"the same person invoices and pays, and nobody checks their work."** Under-billing quietly loses revenue; over-billing loses customers; and one person controlling both ends of the transaction is a theft vector, not just a data-quality problem. Every architectural decision below traces back to fixing that — not just automating the existing (broken) process faster.

## Quick Start

```bash
make build              # uv sync for setup
make run INVOICE=data/invoices/invoice_1003.txt   # the brief's command — live Grok reasoning
make test INVOICE=data/invoices/invoice_1003.txt  # same invoice, offline — no API key needed
make run-all            # every fixture, offline, no API key
make inbox              # invoices awaiting human --resolve
make escalation-report  # historical escalation analysis
make check              # lint + 66-test suite (what CI runs)
```

Every `make` target is a one-line wrapper around a single `uv run ...` command — nothing hidden behind them. Run `make help` (or just `make`) to see exactly what each target runs before you run it. Without `make`, the equivalent raw commands:

```bash
uv sync
uv run python main.py --invoice_path=data/invoices/invoice_1003.txt            # live Grok
uv run python main.py --invoice_path=data/invoices/invoice_1003.txt --offline  # offline
uv run python main.py --all --offline
uv run python main.py --inbox
uv run python main.py --escalation-report
uv run ruff check backend/core/ backend/adapters/ backend/mcp_server/ backend/db/ backend/main.py frontend/ main.py tests/ && uv run pytest tests/ -v
```

`main.py`'s exit codes are meaningful business outcomes, not just success/failure — `0` approve · `1` reject · `2` escalate_to_human · `3` unhandled error. `make run` / `make test` / `make resolve` surface these faithfully, so Make will print e.g. `Error 2` on an escalation; that's the CLI reporting what happened, not the command crashing.

Set `XAI_API_KEY` (and optionally `XAI_MODEL`, default `grok-4`) to use live Grok reasoning for the Approval/QA judgment calls. **Leave it unset (or pass `OFFLINE=1` / `--offline`) and the system runs the exact same pipeline with a deterministic rules-based reasoning adapter instead** — same decisions, same exit codes, zero degradation. This wasn't a fallback bolted on for safety; it's a first-class adapter behind the same interface Grok uses, so the system is fully gradeable without handing out an API key.

## Architecture

**Pattern:** Hexagonal (ports-and-adapters). The domain logic and the LangGraph orchestration never touch a file, a database driver, or an LLM client directly — they depend only on four Ports (`InvoiceSourcePort`, `InventoryLedgerPort`, `ReasoningPort`, `PaymentPort`), and swappable Adapters implement them. That's what makes the offline/online reasoning swap, and the six different invoice formats, clean instead of a pile of `if` statements.

```mermaid
flowchart LR
    ING["Ingestion<br/>(deterministic parse;<br/>LLM-assisted repair only)"] --> VAL["Validation<br/>(all deterministic checks)"]
    VAL -->|"repair needed, max 2x"| ING
    VAL -->|"findings ready"| APP["Approval<br/>(drafts decision + rationale)"]
    APP --> QA["QA / Critic<br/>(adversarial review,<br/>tighten-only, max 2 rounds)"]
    QA -->|"revise"| APP
    QA -->|"concur: approve"| PAY["Payment"]
    QA -->|"tighten"| REJ["Reject"] & ESC["Escalate to Human"]
```

See the [full technical architecture](docs/architecture-diagram.md) for ports, adapters, and infrastructure, or the [product flow](docs/product-flow.md) for the agent journey and end product.

**Five agents, not four.** The case brief specifies four stages; I added a fifth. Approval alone drafting a decision that alone triggers Payment recreates the exact control failure from the business background — one actor's judgment, unchecked, moves money. **QA/Critic** is a second agent that adversarially reviews Approval's draft against the findings before anything reaches Payment. It can only *tighten* a decision (approve→escalate, escalate→reject) or send it back for revision — never loosen one. It's the maker-checker principle applied to the agent layer, mirroring the invoice-ledger fix applied to the human-process layer (below).

**Deterministic where it must be, agentic where it should be.** Every fact — stock levels, math reconciliation, duplicate detection, aggregated quantities across repeated line items — is computed by plain Python, never by an LLM. Findings are data, not opinions. The LLM's job is the judgment call: given these facts, does this decision hold up, and is the reasoning behind it actually sound. This split is also why Grok going down doesn't take the system down — every LLM call is wrapped and falls back to the same deterministic policy the offline adapter uses, with the fallback itself written to the audit log. Ingestion follows the same discipline in miniature: the first pass is always deterministic parsing (no hallucination risk on a dollar amount), and only when Validation names a specific field it couldn't resolve does Ingestion get one targeted LLM call to interpret *that* field — never a blind re-parse, and never free-form extraction from the raw document.

**Format detection fails closed, not open.** Invoice files are identified by content sniff first, file extension second — a `.txt` file that's actually PDF magic bytes gets parsed as PDF. Anything genuinely unrecognized is quarantined rather than crashing the batch: it still produces a result, flagged as a CRITICAL finding that blocks payment, so a malformed or unexpected file in `data/invoices/` degrades to "a human should look at this" instead of "the pipeline died at 2am." Six formats are supported (the case brief asked for four: PDF, CSV, JSON, TXT — this also handles XML and Excel).

**A custom-built local MCP server, not a third-party one.** All database access (inventory, the invoice ledger, the audit log) goes through a small MCP tool server rather than raw SQL calls from agent code — real tool-use, not just prompt engineering. I evaluated existing SQLite MCP servers first: Anthropic's own reference implementation was archived with a disclosed, unpatched SQL injection vulnerability, and the other options I found were either Docker-dependent (one pulls a HuggingFace model at runtime for natural-language SQL, which breaks this case's "no internet" requirement even if unused), Node/Go-based in an otherwise all-Python stack, or read-only by design. So I built a minimal one instead: six typed tools (five for the core pipeline plus one read-only tool supporting `--resolve`, below), every query parameterized, zero raw-SQL surface — no Docker, no network, no injection risk.

**Idempotent payment across both boundaries.** The invoice number crosses `PaymentPort` as a required idempotency key, so retrying after a partial failure returns the provider's original result instead of issuing a second transfer. Separately, the MCP server's `finalize_payment` transaction atomically checks the paid flag, marks the invoice paid, and decrements stock. That two-layer design closes the failure window between an external payment side effect and the local ledger update; SQLite alone cannot make those two systems one atomic transaction. The mock adapter enforces and tests the provider-side contract in memory. A production adapter must forward the same key to a payment provider with durable idempotency support.

**Currency: track, don't fake.** One sample invoice is in EUR. I looked at converting it — found a legitimate MCP currency tool — and then didn't use it, because a live FX lookup means the "no internet" requirement gets violated for exactly one invoice at demo time. The system tracks currency explicitly (`Amount = {value, currency}`) and escalates any non-USD invoice to a human rather than inventing an exchange rate. Honest scope beats a fake conversion rate.

## Testing

66 tests plus one optional live-OCR integration test, `make check` (or `uv run pytest tests/ -v`):
- A golden outcome matrix (`tests/fixtures/expected_outcomes.py`) asserting the exact decision for all 20 non-duplicate fixture files, run against a fresh temp database each time.
- Duplicate-invoice, ledger double-payment-refusal, and provider idempotency-key tests.
- A test proving Ingestion never raises on any of the 21 fixtures, however malformed.
- A test proving the "never silently auto-approve a CRITICAL finding" floor is enforced in code — using a deliberately-wrong stub reasoning adapter, so the test can't pass just because the real adapter happens to be well-behaved.
- Repair-loop tests distinguishing a genuinely fixable field from one that no amount of retrying could resolve (e.g. a due date of literally `"yesterday"` shouldn't burn a retry loop trying to parse it) — and a test proving a repair round actually changes the outcome (calls the verification adapter and gets a different, better value back), not just silently re-running the identical deterministic parse.
- `tests/test_parser_robustness.py`: content-sniff wins over a wrong file extension, an unrecognized payload is quarantined rather than crashing, and an empty/unreadable PDF fails closed through the full pipeline instead of producing a false "clean" result.
- `tests/test_inbox.py` / `tests/test_analysis.py`: `--inbox` lists exactly the still-pending escalations, and `--escalation-report`'s aggregation is tested both in isolation (pure functions over synthetic rows) and end-to-end — including that resolving an escalation via `--resolve` correctly preserves the *original* escalation cause for the report, rather than losing it once the ledger row is overwritten with the human's decision.

`make run-all` / `python main.py --all` (against the live, persistent DB rather than pytest's isolated one) is deliberately *not* the same as the test suite: later invoices in that run see a shared inventory already depleted by earlier approvals, which is realistic production behavior, not a bug.

## Above and Beyond

- Went past the README's four evaluation scenarios: found and handled additional real traps in the sample data — stock exceeded via *aggregated* quantities across repeated line items within one invoice (`invoice_1013`, `invoice_1010`), OCR-corrupted characters (`invoice_1012`'s "2O26"), messy CSV layouts with two different structures (`invoice_1006` vs `invoice_1007`/`1015`), and internally-inconsistent stated totals (`invoice_1009`).
- `--resolve=<invoice_number> --decision=<approve|reject>` — a real workflow for actually resolving an escalated invoice after human review, not just a dead-end log line. `--inbox` lists what's currently waiting on that call, and `--escalation-report` turns the audit trail into an operational summary (pending vs. resolved, approved vs. rejected, and a breakdown of *why* invoices escalate by finding category) — the kind of visibility a VP would actually want, not just a raw table dump.
- Every finding carries structured `raw_evidence` (not prose) so downstream code and a human reviewer can both inspect exactly what triggered it.
- Rich terminal output (per-invoice panels, a findings table, a batch summary) plus a JSON report per invoice in `reports/`.
- The architecture went through an actual adversarial review pass before I wrote a line of code — three independent reviewers (a completeness rubric, a live version-verification pass against PyPI, and an adversarial reviewer trying to construct two spec-compliant implementations that would still be incompatible) caught real gaps — an unspecified shared state schema, an unpinned MCP tool contract, a contradiction between two schema rules — that I fixed before implementation started, not after a bug report.
- Content-sniffing format detection (magic bytes / structural sniff, not just file extension) with fail-closed quarantine for anything unrecognized, plus a 6th supported invoice format (Excel/`.xlsx`) beyond the four named in the case brief.
- Ingestion's repair path is genuinely agentic, not just a retry heuristic wearing an "agent" label: Validation names the specific field it couldn't resolve, and Ingestion gets one targeted LLM call to interpret exactly that field before falling back — never a blind full re-parse, and this was caught and fixed as a real gap between the architecture's stated design and the initial implementation, not designed in from the start.

## How This Was Built (Methodology)

This wasn't vibe-coded. I ran a structured spec-driven workflow (BMAD) end-to-end, and the full decision trail — including the calls I reversed, like the MCP server choice — is committed in [`_bmad-output/`](_bmad-output/). If you want to see the thinking behind the code, start here:

- **[Architecture spine](_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/ARCHITECTURE-SPINE.md)** — the invariants everything was built from.
- **[Adversarial review](_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/reviews/review-adversarial.md)** · **[rubric](_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/reviews/review-rubric.md)** · **[version verification](_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/reviews/review-versions.md)** — the three pre-code review passes and the gaps they caught.
- **[Implementation spec](_bmad-output/implementation-artifacts/spec-invoice-pipeline.md)** — the machine contract the build was driven from.
- **[Brainstorming session](_bmad-output/brainstorming/brainstorm-agent-architecture-2026-07-10/)** — where the five-agent shape came from.

(The BMAD framework itself is installed locally but git-ignored — only the artifacts it produced are checked in.)

## Observability

Every run writes structured, machine-parseable JSON lines to `logs/pipeline.jsonl` (one object per event: timestamp, level, logger, message) alongside the human-readable Rich console output — `tail -f logs/pipeline.jsonl | jq` works. That's separate from the `audit_log` table, which is the business-level audit trail (decisions, rationale, payment finalization, reasoning fallbacks), not a log stream. Combined with `--inbox` and `--escalation-report`, you can answer "what's pending," "what happened," and "why" without opening a database client.

Full assessment — what's solid, what's a deliberately deferred gap, and what would trigger closing each one — in [`docs/productionization-notes.md`](docs/productionization-notes.md).

## Known Limitations (Scoped Out, Deliberately)

- Item matching is exact (case/whitespace/punctuation-normalized), not fuzzy — good enough for these fixtures, would need a real fuzzy-match library for messier real-world OCR.
- The audit log is append-only but not cryptographically tamper-evident.
- No distributed tracing / LLM observability platform (Langfuse, etc.) — the JSON log lines and audit trail (above) cover this prototype's scale; a platform earns its keep once there's enough call volume to need sampling, cost dashboards, or prompt-version diffing.
- Postgres and a web UI were both explicitly out of scope for a local CLI prototype; SQLite and `rich` terminal output cover the requirements without the added complexity.

## Productionization Roadmap

Honest next steps if this moved beyond a prototype, not just a list of things I didn't get to:

- **Per-agent model routing.** Every LLM call currently goes through one Grok model, regardless of stakes. `Ingestion.verify_field` (interpret one ambiguous string) and `Approval`/`QA` (decide whether real money moves) have very different cost/quality tradeoffs — a router (e.g. LiteLLM) sitting behind `ReasoningPort` could send the former to a cheaper/faster model and the latter to the strongest available one, plus give automatic fallback to a second *provider* if Grok itself is down, not just the existing offline-rules fallback. Didn't build this because there's only one provider in play right now and no data yet on where the cost/latency actually hurts — but the port boundary is exactly where it would slot in without touching any agent code.
- **Cryptographic audit-log integrity** (hash-chained or externally anchored) once the audit trail needs to survive an adversarial insider, not just accidental data loss.
- **LLM observability platform** once call volume justifies it (see Known Limitations, above).

Full reasoning, including where the model-routing seam actually lands in the code, in [`docs/productionization-notes.md`](docs/productionization-notes.md).

END OF WRITEUP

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
