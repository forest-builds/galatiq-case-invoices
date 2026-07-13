# Productionization Notes

This is the decision record behind two sections of `README.md` — [Productionization Roadmap](../README.md#productionization-roadmap) and [Observability](../README.md#observability) — for whoever picks this work up next. Those sections give a reader the conclusion; this doc gives the reasoning, so a future change doesn't have to re-derive it from scratch.

## 1. Per-Agent Model Routing

### Current state

One provider (xAI Grok), one model (`XAI_MODEL`, default `grok-4`), called from exactly three places, all through the same `GrokReasoningAdapter` instance:

| Call site | What it asks the model to do | Actual stakes |
|---|---|---|
| `Ingestion.verify_field` (`core/agents/ingestion.py`) | Interpret one ambiguous string (a vendor name, a due date) that deterministic parsing already flagged | Low — narrow, single-field, bounded blast radius |
| `Approval.draft_approval` (`core/agents/approval.py`) | Decide approve / reject / escalate given the full findings list | High — this decision, if wrong, either pays something it shouldn't or blocks something legitimate |
| `QA.critique` (`core/agents/qa_critic.py`) | Adversarially review Approval's draft before anything reaches Payment | High — this is the maker-checker control; a weak critique here defeats the whole point of having QA as a separate agent |

Every call is wrapped in a try/except that catches `core.errors.ReasoningError` and falls back to `OfflineReasoningAdapter` (AD-15) — so there's already a fallback mechanism in this system. It's important to be precise about what kind it is: it's a **capability fallback** (LLM judgment → deterministic rules, same process, same call), not a **provider fallback** (Grok → a different model/vendor, still using LLM judgment). Model routing is about the second kind.

### Why this isn't built now

1. **Nothing to route to.** A router's value is choosing between multiple models or providers. With one provider in play, a router is a pass-through wrapper — no dispatch logic actually executes.
2. **No data to route *on*.** The honest argument for tiering (cheap model for `verify_field`, strongest model for `Approval`/`QA`) is a cost/latency optimization. Optimizing before you've measured is guessing. This system hasn't run at enough volume to know whether `verify_field` calls are even a meaningful fraction of total LLM spend — for the 21 sample fixtures, the repair path never fires at all (see `tests/test_pipeline.py::test_ingestion_repair_round_actually_changes_the_result`, which has to construct a synthetic case because none of the real fixtures need a repair round).
3. **It's not what the case asked for.** The brief says "use Grok as the core reasoning engine." Building multi-provider routing now would be solving a problem the assessment didn't pose, at the cost of time better spent on the actual four (five) stages.

None of these are "it's a bad idea" — they're "it's not load-bearing yet."

### Where it slots in when it does become load-bearing

The seam is `core/ports.py`'s `ReasoningPort` abstract class. Nothing about `Approval`, `QA`, or `Ingestion` would change — they already only know about `ReasoningPort`'s three methods (`draft_approval`, `critique`, `verify_field`), never about `GrokReasoningAdapter` directly. The change is entirely inside a new adapter:

```
adapters/reasoning/
  grok.py       # current: one ChatXAI instance, all three methods
  offline.py    # current: deterministic fallback, unchanged
  routed.py     # new: ReasoningPort impl backed by a Router (e.g. litellm.Router)
```

`routed.py` would hold a small per-call-site model map — something like `{"verify_field": "grok-4-mini", "draft_approval": "grok-4", "critique": "grok-4"}` — and a `litellm.Router` (or hand-rolled equivalent) configured with fallback deployments for provider-level redundancy. `adapters/reasoning/__init__.py`'s `get_reasoning_port()` factory picks which adapter class to instantiate — that's the one line that changes to turn routing on.

Two things worth deciding *before* building it, not after:

- **Does `verify_field` actually get materially worse answers from a cheaper model?** If the quality gap is real, the "obviously safe to downgrade" call site isn't so obvious. Needs an eval, not an assumption.
- **What's the fallback policy when a second provider is also down?** The existing offline adapter is the correct final fallback either way — a provider-level router should degrade to it, not replace it.

### Trigger conditions for actually building this

- Real usage data shows LLM cost or latency is a meaningful line item, and the three call sites have different-enough profiles to justify tiering.
- A genuine uptime requirement makes single-provider dependency unacceptable (Grok's own outages, not just malformed-response handling, which the existing `ReasoningError` path already covers).

## 2. Observability, Traceability, Auditability

### What's solid today — don't rebuild this

- **`audit_log` table** (`mcp_server/server.py`, `db/seed.py`) — an append-only, per-invoice event log. Every consequential thing writes a named event: `escalated_snapshot`, `payment_finalized`, `rejected`, `reasoning_fallback`, `critical_floor_override`, `qa_cap_exhausted`, `pre_resolution_state`. This is the business-level audit trail — it answers "what happened to invoice X and why," not "what did the process do internally."
- **`--inbox` / `--escalation-report`** (`main.py`, `core/analysis.py`) — turn that raw event log into operational answers instead of requiring someone to write SQL: what's waiting for a human right now, and what's the historical pattern of *why* things escalate (cause breakdown by finding category, resolution outcomes). The `pre_resolution_state` event specifically exists so that resolving an escalation via `--resolve` doesn't destroy the original escalation reason — `record_decision` overwrites the ledger row's `rationale` field with the human's decision, so the original cause is snapshotted to `audit_log` *before* that overwrite happens. Losing that would make `--escalation-report` useless for anything resolved.
- **Structured JSON-lines logs** (`logs/pipeline.jsonl`, `main.py`'s `_JsonLinesFormatter`) — every log statement from every agent, machine-parseable (`timestamp`, `level`, `logger`, `message`), alongside the Rich console output humans actually read. This is process-level ("ingestion: parsing X, repair_round=0"), distinct from the business-level `audit_log` table above — the two answer different questions and shouldn't be collapsed into one mechanism.
- **Per-invoice JSON reports** (`reports/<invoice_number>.json`) — the terminal state of a single run, useful for scripting against results without re-parsing console output.

Together, these cover the three things usually meant by "observability" for a system at this scale: what's happening now (console + inbox), what happened (audit log + reports), and why (escalation report's cause breakdown).

### What's a real, consciously deferred gap

- **No cryptographic tamper-evidence on `audit_log`.** It's append-only by convention (nothing in the code prevents a row from being altered directly in SQLite by someone with file access), not by construction. A real implementation needs hash-chaining each row to the previous one (or periodic external anchoring) so tampering is *detectable*, not just discouraged. Not built because the current threat model is "accidental data loss / bugs," not "adversarial insider with DB access" — building crypto-integrity for a threat that isn't in scope yet is effort spent on the wrong risk.
- **No LLM tracing/observability platform** (Langfuse, LangSmith, etc.). What those platforms add over structured logs: prompt-version diffing across changes, cost dashboards, sampling at volume, and correlating a single LLM call to the exact prompt/response pair for debugging a bad decision after the fact. At 21 fixtures and three call sites, `logs/pipeline.jsonl` plus the `audit_log` table already answer "why did this decision happen" — a platform earns its cost once call volume is high enough that grepping a log file stops being the fastest way to answer that question.
- **No unified trace/run ID.** Console log lines, `audit_log` rows, and `reports/*.json` are correlated informally today — by `invoice_number` and wall-clock proximity, not a single ID threaded through a run. This is the cheapest of the three gaps to close (a UUID generated once per `GraphState` and included in every log line + audit entry) and the one most worth doing first if someone continues this work and needs to debug a specific run precisely.

### Trigger conditions for closing these

- Tamper-evidence: the moment this handles real money and needs to survive a dispute or an internal-fraud investigation, not just a bug report.
- A tracing platform: once call volume makes manual log inspection genuinely slow, or once there's a second person operating this who wasn't the one who wrote the prompts.
- Trace IDs: cheap enough that "the next time debugging a specific run is annoying" is a reasonable trigger — no need to wait for scale.
