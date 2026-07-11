# Review — ARCHITECTURE-SPINE.md (Galatiq Invoice-Processing Multi-Agent Prototype)

**Verdict:** The domain/business-rule layer (findings model, currency, ledger idempotency, QA monotonic-tightening, canonical schema) is unusually specific and well-justified for a feature-altitude spine, but the cross-cutting "plumbing" layer — the LangGraph shared-state shape, error propagation across Ports, and the escalate-to-human resumption mechanism — is left implicit or contradictory, which is exactly where two independent builders would diverge into incompatible code.

## Critical findings

### C1 — No error/exception-propagation convention across Ports
Nothing in the spine (not an AD, not a Consistency Conventions row, not Deferred) says how a Port implementation signals failure to the Core: exceptions with a defined hierarchy, a `Result`/`Either`-style return wrapper, or plain `None`/bool sentinels. This is normally one of the first things a hexagonal-architecture spine pins down, because it's the literal shape of the seam between Core and every Adapter.

Concrete divergence: AD-9 says the invoice ledger "rejects a second payment attempt against an already-paid invoice number" — but *how*? One builder implements `mark_paid` to raise `AlreadyPaidError` and has `core/agents/payment.py` catch it; another has it return `{"ok": False, "reason": "already_paid"}` and has the agent branch on a dict key. Both are "compliant" with AD-9's prose, but `core/agents/payment.py` written against one convention breaks against a `mcp_db` adapter written against the other. Same ambiguity applies to `ReasoningPort` failures (bad LLM output, timeout) and `InvoiceSourcePort` failures (corrupt file).

**Fix:** Add an AD (or a Consistency Conventions row) that fixes the error-signaling contract for all four Ports — e.g. "every Port method that can fail raises a typed exception from a shared `core/errors.py` hierarchy; adapters never return sentinel error values."

### C2 — Escalate-to-human resumption mechanism is undefined and appears to contradict the stated operational envelope
The second Mermaid diagram encodes `ESC -->|"resolved"| APP` — i.e., after a human resolves an escalation, control returns to the Approval node and the graph continues. No AD, no Consistency Conventions row, and no line in the "Operational envelope" paragraph explains what "resolved" means mechanically. The operational envelope explicitly commits to "single local process, single CLI invocation... no background servers" — which is in tension with a graph edge that implies the LangGraph run pauses mid-execution, waits on an out-of-band human decision, and then resumes into Approval. Is this:
(a) a blocking terminal prompt mid-CLI-run,
(b) the CLI simply exits after recording `escalated` in the ledger, with a *second, separate* CLI invocation later "resolving" and re-entering the graph from Approval, or
(c) something else?

Concrete divergence: builder A implements a blocking `input()` prompt inside the QA/Approval loop; builder B implements escalation as a terminal state that requires a distinct `main.py --resolve=<invoice_number>` command reading from the ledger. Both match the diagram's arrow at a glance; their `core/graph.py` topologies, ledger schemas, and CLI surfaces are incompatible.

**Fix:** Either add an AD stating explicitly how escalation resolution happens (interactive prompt vs. separate CLI re-entry vs. out-of-scope-for-this-round/left as a terminal state with no automated resumption), or remove the `ESC -->|"resolved"| APP` edge from the diagram if resumption is genuinely out of scope and replace it with a terminal node.

## High findings

### H1 — LangGraph shared-state schema is never specified
AD-1 makes the LangGraph `StateGraph` the application service and the central orchestration mechanism, yet the document never states what the state object flowing between the five nodes actually contains. Is it literally the `Invoice` domain object with agent-appended fields? A wrapper struct holding `invoice`, `findings`, `decision`, `repair_count`, `qa_round_count`, `current_stage`, `error`? This is arguably the single highest-leverage compatibility contract in a LangGraph-based system — every node function's signature is defined by it.

Concrete divergence: two builders each write `core/agents/validation.py` against a self-invented state shape; they compile and pass their own unit tests but cannot be wired into the same `graph.py`, and the repair-loop/round-counters required by AD-6/AD-7 have no agreed home.

**Fix:** Add a short AD (or extend AD-1) that names the `GraphState` TypedDict/BaseModel and its required fields, or at minimum explicitly defer it with a note that it's the first thing the next altitude (epics/stories) must pin down before any two agent modules are written in parallel.

### H2 — Ingestion↔Validation repair-loop cap and trigger condition are decided in the wrong place, and the trigger is undefined
AD-6 introduces "an extraction-repair loop back to Ingestion" but states no cap and no trigger condition. The cap ("2 rounds") only appears as a parenthetical aside inside AD-7 ("capped at 2 rounds (mirrors the Ingestion repair-loop cap)") — a rule about QA↔Approval, not about Ingestion↔Validation. A builder implementing AD-6 in isolation has no textual basis for a cap and could reasonably ship an unbounded retry loop. Separately, AD-11 states "only Validation is allowed to turn 'weird' into a Finding" and Ingestion must always produce a complete `Invoice` — but then what condition causes Validation to loop back to Ingestion for repair, as opposed to simply emitting a Finding? That boundary is never drawn.

Concrete divergence: builder A treats every ambiguous field as an immediate Finding (no loop-back, AD-6's loop never fires); builder B loops back to Ingestion for anything with a populated `raw_extraction_notes`, capped only by builder-chosen limits (3, 5, unbounded) since AD-6 gives none directly.

**Fix:** State the cap and the trigger condition directly under AD-6's own Rule, not as an aside under AD-7.

### H3 — `mcp` package is the one Stack entry left unversioned
Every other Stack entry carries an exact, PyPI-verified version (`langgraph 1.2.9`, `langchain-openai 1.3.3`, `pydantic 2.13.4`, `pdfplumber 0.11.10`, `rich 15.0.0`, `pytest 9.1.1` — all independently confirmed current as of 2026-07-10 during this review). `mcp` is listed as "official Python SDK, stdio transport" with no version. Given AD-4 builds the entire DB-access boundary on this SDK, an unpinned version is the kind of gap that lets `uv.lock` resolve to different `mcp` versions on different machines/times, with the stdio transport API surface (which has changed across `mcp` releases) diverging silently.

**Fix:** Pin an exact `mcp` version in the Stack table, verified the same way the other six were.

## Medium / Low findings

- **M1 (AD-3 vs AD-11 boundary):** AD-3 says the Ingestion agent "verifies/repairs" deterministic parser output; AD-11 says Ingestion must always emit a complete object and never drop/guess/reject a field, and that only Validation may create Findings. What concrete action counts as "repair" under this constraint (e.g., is correcting an OCR-garbled digit a "repair," or is it "guessing"?) is thin enough that two builders could implement very different Ingestion-agent aggressiveness. Worth one clarifying sentence, not a new AD.
- **M2 (no output/report contract):** The spine never defines the shape of the CLI's actual deliverable per invoice (JSON report, human-readable table via `rich`, exit codes for `approve`/`reject`/`escalate`). This is the tangible output of the prototype and is currently unconstrained by any AD or convention.
- **M3 (golden-matrix contract undefined):** `tests/fixtures/EXPECTED_OUTCOMES.py` is named in the Structural Seed as the golden test matrix but its schema (what it maps invoice → expected outcome as) is never defined anywhere, despite tests being how this prototype will presumably be graded/verified.
- **L1 (no logging convention):** `rich` is pinned specifically for terminal output, but there's no line on log format/level/destination or how it relates to `audit_log`. Low risk given the prototype's small scope.
- **L2 (item-matching semantics):** AD-11's `matched_item` fuzzy/exact-matching semantics (case sensitivity, whitespace) are left to the (correctly) deferred "Fuzzy OCR item-matching" item — fine to leave for story level, noting only for completeness.

## What's genuinely solid (for calibration)

- Both Mermaid diagrams are syntactically valid, non-empty, and the dependency-direction diagram correctly encodes hexagonal dependency rules (Core → Ports only, Adapters -.implements.-> Ports, Adapters → External, explicit "never depends on" edges from Core to Adapters/External).
- The Consistency Conventions table is concrete, not vague placeholder prose — it names actual entity/port/field names, the exact Finding shape and enum values, and the exact config var.
- The operational envelope (the dimension most feature-altitude drafts skip) is actually covered in real detail: single-process/single-invocation, `uv` dependency management, env-var-gated online/offline mode, MCP-as-subprocess-over-stdio, explicit "no Docker, no background servers, single environment" — this is a genuine strength, not a gap.
- All six versioned Stack entries were independently checked against PyPI during this review and are accurate as of the document's date — no fabricated or stale versions among them (the one gap is `mcp`'s missing version, noted in H3).
- The open question about the Grok model string is correctly flagged as unresolved — and is in fact more urgent than the document states, since `grok-3` requests were already being redirected to `grok-4.3` as of May 2026, ahead of this document's July 2026 date.
