---
name: 'Adversarial Review — Galatiq Invoice-Processing Architecture Spine'
type: review
reviews: '_bmad-output/planning-artifacts/architecture/architecture-galatiq-case-invoices-2026-07-10/ARCHITECTURE-SPINE.md'
created: '2026-07-10'
---

# Adversarial Review — ARCHITECTURE-SPINE.md

## Verdict

The spine pins agent topology, DB access, and arithmetic ownership tightly, but leaves the actual wire formats two independent builders would need to agree on — the LangGraph shared state, the domain object field lists, the Approval↔QA revision payload, and the MCP tool signatures — loose enough that two spec-compliant implementers will produce code that cannot be plugged together without a rewrite.

---

## Critical Findings

### C1. AD-11 directly contradicts AD-12 on the Invoice field list

- **Builder A** reads AD-12 literally ("no other additions" beyond vendor, amount, items, due_date, invoice_number, unit_price, currency) and implements `Invoice` with exactly those single-valued fields. To satisfy AD-11's raw/parsed requirement without adding top-level fields, A pushes all raw/parsed pairs down into a side structure (e.g. `raw_extraction_notes: dict`), keeping `Invoice.due_date` as one field.
- **Builder B** reads AD-11 literally ("every field that can be ambiguous carries both a raw and a parsed representation, e.g. `raw_due_date` + `parsed_due_date`") and implements `Invoice.raw_due_date`, `Invoice.parsed_due_date`, `Invoice.raw_vendor`, `Invoice.parsed_vendor`, etc. as literal top-level fields.
- **Why incompatible:** These are not two interpretations of an underspecified area — they are two mutually exclusive readings of two ADOPTED ADs that name the same entity. `invoice.due_date` exists on A's object and not on B's; `invoice.parsed_due_date` exists on B's and not on A's. Any code written against one (e.g. `core/agents/validation.py` by a third party) breaks against the other's `Invoice`.
- **Fix (new AD text):** Amend AD-12 to explicitly carve out the AD-11 raw/parsed doubling as *not* counted against "no other additions," and enumerate the exact field list including the doubled pairs, e.g.: `Invoice{invoice_number, vendor_raw, vendor_parsed, amount, due_date_raw, due_date_parsed, currency, line_items: list[LineItem]}` with `LineItem{raw_name, matched_item, quantity, unit_price, ...}` — i.e. AD-12 should state the *actual* Pydantic field list, not a prose description of which business concerns are covered.

### C2. LangGraph shared `GraphState` schema is never defined

- **Builder A** (owns `core/graph.py` + Validation/Ingestion nodes) defines the state as a TypedDict/Pydantic model with keys `{invoice, findings, revision_count, decision_history}`, and stores the QA↔Approval round counter under `revision_count`.
- **Builder B** (owns `core/agents/qa_critic.py`) works from AD-7 ("capped at 2 rounds") alone, with no schema to read, and implements QA to read/write `state["qa_round"]` and `state["qa_notes"]`, assuming those keys exist.
- **Why incompatible:** LangGraph nodes are plain functions over one shared mutable state object; there is exactly one schema in the running graph. A's graph never populates `qa_round`/`qa_notes`, so B's node either crashes on a missing key or silently starts every invoice at round 0 with no memory of prior QA feedback, defeating AD-7's cap and AD-6's self-correction intent. Both builders are fully AD-1/AD-6/AD-7-compliant; neither violates a single rule as written.
- **Fix (new AD text):** Add an AD (or extend AD-1) that pins the literal `GraphState` schema — every key, type, and which node(s) may write to it — the same way AD-13 pins `Finding`. At minimum: `invoice`, `findings`, `approval_decision`, `qa_revision_count` (int, incremented only by the QA node, read by the conditional edge that routes QA→Approval vs QA→Payment/Reject/Escalate), and the QA feedback payload from C-finding below.

### C3. `Amount` compound object vs. flat `amount`+`currency` fields

- **Builder A** reads AD-10 literally ("`Amount` is always `{value, currency}`... never a bare numeric") and implements `Invoice.amount: Amount` (nested object), with no separate top-level `currency` field since it's embedded in `amount`. Same treatment applied to `LineItem.unit_price: Amount`.
- **Builder B** reads AD-12's field enumeration literally ("plus invoice_number, per-line unit_price, and currency" — three siblings) and implements `Invoice.amount: float`, `Invoice.currency: str` as flat sibling fields, and `LineItem.unit_price: float` (bare numeric, currency assumed to equal the invoice's).
- **Why incompatible:** A's `invoice.currency` doesn't exist (it's `invoice.amount.currency`); B's violates AD-10's "never a bare numeric" as read by A. Any Validation/Approval code checking `invoice.currency != "USD"` for AD-10's `CURRENCY_MISMATCH` finding will crash on A's object and silently work on B's, or vice versa depending on which builder wrote that check.
- **Fix (new AD text):** Pin the literal type: `Amount = {value: Decimal, currency: str}` as a reusable Pydantic model; every monetary field (`Invoice.amount`, `LineItem.unit_price`, any computed `line_total`) is typed `Amount`, full stop, with zero bare-numeric monetary fields anywhere in `domain.py`. Fold this into AD-12 or AD-13's companion so there's one canonical field list, not two ADs half-describing it.

### C4. `InvoiceSourcePort` return type is unpinned — who builds the `Invoice` object?

- **Builder A** (owns `adapters/parsers/*`) reads AD-3 ("Parsing... is deterministic code") as meaning the parser adapter is responsible for producing the full domain object, and implements `InvoiceSourcePort.parse(path) -> Invoice` — the adapter directly constructs and Pydantic-validates the complete `Invoice`.
- **Builder B** (owns `core/agents/ingestion.py`) reads AD-3's second sentence ("The agent layer verifies/repairs the deterministic output") as meaning the agent assembles the final domain object, and expects `InvoiceSourcePort.parse(path) -> dict[str, Any]` (a raw field bag) that the Ingestion *agent* turns into `Invoice` plus `raw_extraction_notes`.
- **Why incompatible:** This is a hard interface boundary (the actual `Port` method signature) that neither AD-3 nor `core/ports.py`'s description pins. A's adapter returns something B's agent code doesn't know how to consume (a fully-typed `Invoice` when it expected a dict to assemble), and hexagonal purity is violated either way depending on which reading a reviewer takes (should adapters construct domain objects, or only core?).
- **Fix (new AD text):** Extend AD-3 with the literal method signature: `InvoiceSourcePort.parse(path: str) -> RawExtraction` where `RawExtraction` is a named intermediate Pydantic model (not `Invoice`, not a bare dict) that the Ingestion agent maps into `Invoice`. Name and shape `RawExtraction` explicitly, since it's now a second shared entity alongside `Invoice`.

### C5. MCP tool signatures are named but not specified — the hardest boundary in the system to patch after the fact

- **Builder A** (owns `mcp_server/server.py`) implements `check_stock(item_name: str, quantity: int) -> {"in_stock": bool, "available_qty": int}` — one tool call per line item, matching a naive reading of "check stock."
- **Builder B** (owns `adapters/mcp_db/`, the client) — needing to check stock for every line item in an invoice in one Validation pass, and with nothing in AD-4 forbidding it — calls `check_stock(items: list[{"name": str, "qty": int}]) -> list[bool]`, a batched signature, because that's the natural shape for "validate this invoice's stock."
- **Why incompatible:** This is not two Python objects that merely fail a runtime `isinstance` check inside one process — it's two independently-runnable programs (server subprocess, client process) exchanging JSON over stdio per the MCP protocol. The mismatch surfaces as a tool-schema validation error at the MCP layer, with no compiler and no shared import to catch it at build time. The same ambiguity applies to `record_decision` (is it called once per invoice at the end of the QA loop, or once per revision round for audit purposes — see H2) and `is_duplicate_invoice` (does it take `invoice_number: str` alone, or the full invoice for content-based dedup?).
- **Fix (new AD text):** Extend AD-4 with a literal signature table for all 6 tools — parameter names, types, return shape, and idempotency/call-cardinality contract — the same rigor already given to the *existence* of the 6 tools. E.g.:
  - `check_stock(item_name: str, quantity: int) -> CheckStockResult{in_stock: bool, available_qty: int}` (single-item; Validation loops over line items)
  - `is_duplicate_invoice(invoice_number: str) -> bool`
  - `record_decision(invoice_number: str, decision: Literal["approve","reject","escalate_to_human"], rationale: str, round: int) -> None` — called exactly once, after the QA loop terminates (not per draft)
  - `mark_paid(invoice_number: str) -> bool` (False/raises if already paid — the AD-9 idempotency check)
  - `decrement_stock(item_name: str, quantity: int) -> None`
  - `append_audit_log(invoice_number: str, event: str, detail: str) -> None`

---

## High Findings

### H1. QA→Approval "revise" bounce-back payload is unspecified — the loop can spin without converging

- **Builder A** (owns `qa_critic.py`) writes QA's specific objection into new state, e.g. `state["qa_feedback"] = "rationale contradicts CRITICAL finding X; tighten to escalate"`, intending Approval to read and address it on the next pass.
- **Builder B** (owns `approval.py`) implements Approval as a pure/stateless re-derivation: given `invoice` + `findings`, always produce the same draft decision + rationale, with no code path that reads any QA-feedback field (since AD-6/AD-7 never named one, B never built for it).
- **Why incompatible:** Both are individually AD-6/AD-7-compliant ("draft-then-critique," "bounce back... for revision," "capped at 2 rounds"). But wired together, Approval's second draft is identical to its first (B never consumes A's feedback), so QA bounces again, burns the second (and final) round, and the cap is hit having made zero actual progress — the self-correction loop AD-6 exists to provide never functions, while every individual AD is satisfied to the letter.
- **Fix (new AD text):** Pin the exact payload on the revise edge: QA must write a structured `CritiqueNote{targeted_findings: list[Finding], required_change: str}` (or similar) into graph state; Approval's node signature must take that note as an explicit input on revision passes and is required to reference it in the new rationale. This is the single most important behavioral contract in the two-agent loop and currently has zero specification.

### H2. Behavior at 2-round cap exhaustion is unpinned

- **Builder A** treats hitting the cap as itself a failure signal and hard-codes: on cap exhaustion, force `escalate_to_human` regardless of what QA's last critique said — reasoning this is consistent with the "CRITICAL finding can never silently auto-approve" floor in AD-7.
- **Builder B** treats the cap purely as a loop-termination guard: on cap exhaustion, accept whatever Approval's last (post-2nd-revision) draft decision is and send it downstream unchanged, reasoning AD-7 only says QA can't *loosen*, and if QA's last action already tightened the decision as far as it's willing to go, that tightened decision stands.
- **Why incompatible:** On the same input invoice with an unresolved QA/Approval disagreement, A always outputs `escalate_to_human`; B may output `reject` or even `approve` (if QA's last tightening move was `escalate → reject` and it stops there). Different final outcomes on identical inputs, both fully AD-7-compliant, is exactly the kind of nondeterminism a maker-checker/audit-focused prototype cannot tolerate.
- **Fix (new AD text):** Extend AD-7: "If the 2-round cap is reached without QA concurrence, the pipeline forces `escalate_to_human` unconditionally, regardless of Approval's or QA's last state" (or the opposite, explicitly) — pick one, state it as a rule, not an inference from the CRITICAL-floor language.

### H3. Payment-stage call ordering / atomicity between `mark_paid` and `decrement_stock` is unpinned

- **Builder A** calls `decrement_stock` first, then `mark_paid` — reasoning stock should be reserved before the payment is recorded as final.
- **Builder B** calls `mark_paid` first, then `decrement_stock` — reasoning AD-9's idempotency guarantee (reject a second payment on an already-paid invoice) is the load-bearing safety check, so it should happen first, before mutating inventory.
- **Why incompatible:** AD-4/AD-9 pin the ledger's *idempotency* property but not the *sequencing* or *atomicity* of the two-call sequence, and each MCP tool call is presumably its own SQLite transaction (nothing states otherwise). Under A's order, a `decrement_stock` success followed by a `mark_paid` failure (e.g. a race where the invoice got marked paid by a concurrent path) leaves inventory decremented for an invoice never recorded paid. Under B's order, the mirror failure leaves a paid invoice with stock never decremented. Both builders satisfy every AD; the system's consistency under partial failure depends entirely on an ordering choice neither AD makes.
- **Fix (new AD text):** Extend AD-9 to pin call order and failure handling explicitly, e.g.: "Payment executes `mark_paid` first; on success, `decrement_stock` is attempted, and any failure there is written to `append_audit_log` as a reconciliation flag rather than rolled back (no cross-tool-call transactions exist)." Or, simpler: fold both into a single new MCP tool `finalize_payment(invoice_number, line_items) -> PaymentResult` so atomicity is the server's problem, not two independently-ordered client calls.

---

## Medium Findings

### M1. `ApprovalDecision` is named as a canonical entity but has zero pinned fields

AD-2 says QA reviews "Approval's draft decision + rationale," implying at minimum `{decision, rationale}`, but nothing says whether `ApprovalDecision` also carries `round`, `previous_decision`, `findings_considered`, or a timestamp/agent-identity field. One builder (Approval owner) emits a bare `{decision, rationale}`; another (QA owner, needing to detect "did Approval actually change anything between rounds" to enforce monotonic tightening per AD-7) expects `ApprovalDecision.round: int` and `ApprovalDecision.previous: ApprovalDecision | None` to exist on the object itself rather than in graph state. **Fix:** Pin `ApprovalDecision{decision: Literal[...], rationale: str, round: int}` with the same rigor as AD-13's `Finding` — it's referenced by name in the Consistency Conventions table as a canonical entity but never actually defined.

### M2. `Finding.raw_evidence` type is unpinned (string vs. structured)

AD-13 fixes the four keys of `Finding` but not the type of `raw_evidence`. Builder A implements it as `str` (human-readable citation, e.g. "line 3: unit_price 12.50 vs catalog 10.00"). Builder B implements it as `dict` (e.g. `{"line_index": 2, "field": "unit_price", "expected": 10.0, "actual": 12.5}`) so QA/Approval code can programmatically inspect specific values rather than re-parsing prose. If QA's tightening logic branches on `finding.raw_evidence["field"]`, it crashes against Builder A's string. **Fix:** Pin `raw_evidence: dict[str, Any]` (or a typed union per category) in AD-13 directly, since "reason over the finding list" (AD-13's own language) implies structured, not prose-only, evidence.

### M3. Findings-list ownership after Validation is ambiguous

AD-13 binds `core/agents/qa_critic.py` among the modules subject to "Findings are produced only by deterministic validation tools" — which permits QA to invoke the same deterministic tool functions Validation used, and by implication append new `Finding`s mid-pipeline. Builder A (Validation owner) treats `findings: list[Finding]` as closed/immutable once Validation completes (e.g. persists a finalized count to `audit_log` before Approval runs, or converts the list to a tuple). Builder B (QA owner) re-invokes a deterministic math-mismatch check during critique and appends a new `Finding` to the shared list. Under A's design this either fails (immutable) or silently diverges from what was already logged. **Fix (defer explicitly with a note):** this is plausibly fine to leave for the epic/story level as long as the GraphState fix (C2) explicitly marks `findings` as append-only-by-{Validation, QA} vs. write-once-by-Validation — one sentence resolves it, but it does need to be that one sentence, not silence.

### M4. Ingestion repair-loop feedback (Validation→Ingestion) has the same unspecified-payload risk as H1

AD-6 says "Validation includes an extraction-repair loop back to Ingestion" but, like the QA loop, never states what travels on that edge — the specific field(s) flagged as malformed, or just a generic "retry" signal. Lower severity than H1 because AD-11's raw/parsed-field discipline means Ingestion isn't discarding information between attempts, but a builder who re-parses from scratch with no targeting information on retry can loop twice without ever fixing the flagged field. **Fix (defer explicitly with a note):** resolve alongside H1 using the same `CritiqueNote`-style structured payload, or explicitly note in the spine that this is acceptable to leave to story-level design since the blast radius (an extraction retry, not a payment decision) is much smaller than the QA/Approval loop.

### M5. Port method signatures are entirely unspecified (all four ports)

`core/ports.py` names `InvoiceSourcePort`, `InventoryLedgerPort`, `ReasoningPort`, `PaymentPort` and gives each a one-line purpose, but zero method names or signatures appear anywhere in the spine — not even for the two ports (`ReasoningPort`, `InventoryLedgerPort`) that every one of the five agents depends on. In principle this is "just" an implementation detail deferrable to the person who writes `ports.py` — but since `core/agents/approval.py` and `core/agents/qa_critic.py` are separate files plausibly built by separate people who both call into `ReasoningPort`, and `core/agents/validation.py`/`payment.py` both call into `InventoryLedgerPort`, two agent-node builders working only from this spine can each invent an incompatible method contract (e.g. `reasoning.ask(prompt: str) -> str` vs `reasoning.critique(draft, findings) -> CritiqueResult`) before `ports.py` is written to reconcile them. **Fix (defer explicitly with a note):** acceptable to defer to story-level as long as one story explicitly owns writing `ports.py` *before* any agent node story starts, and that ordering constraint is stated — right now nothing in the spine sequences "ports before agents."

---

## Suggested Priority

Fix C1–C5 before any two people start building in parallel — they're wire-format/interface contradictions, not style choices, and every one of them produces a runtime crash or silent data loss rather than a code-review nit. H1–H3 should be resolved before the QA↔Approval loop and Payment stage are implemented, since they determine correctness of the prototype's core differentiation claim (maker-checker segregation actually working, not just being topologically present). M1–M5 can be resolved with one or two sentences each added to the spine, or explicitly deferred with a one-line ordering/ownership note as suggested above.
