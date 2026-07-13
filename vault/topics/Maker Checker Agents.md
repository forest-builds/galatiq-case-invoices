---
tags: [topic, architecture]
---

# Maker Checker Agents

## Pattern

**Approval** drafts a decision + rationale.  
**QA/Critic** adversarially reviews against Findings. Authority is **tighten-only** (never loosen). Max revision rounds capped in the graph.

Mirrors human [[Segregation of Duties]] at the agent layer — same spirit as the invoice ledger for payment idempotency.

## Links

- [[Galatiq Case]]  
- [[Segregation of Duties]]  
- [[Deterministic vs Agentic]]  
- [[Home]]  
- [[Invoice Intake]]  
- Code: `core/agents/approval.py`, `core/agents/qa_critic.py`, `core/graph.py`
