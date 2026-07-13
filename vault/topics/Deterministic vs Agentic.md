---
tags: [topic, architecture, foundation]
---

# Deterministic vs Agentic

## Split

| Layer | Owner | Examples |
|-------|--------|----------|
| Facts | Deterministic code | Parse → `RawExtraction`, stock checks, math, duplicates |
| Judgment | Agents (LLM or offline rules) | approve / reject / escalate rationale |
| Repair | Narrow agent pass | Only fields Validation names; never free-form whole-doc extraction |

## Why

LLMs must not invent dollar amounts or stock. Policy can still be agentic. Offline adapter mirrors online policy so the case grades without an API key.

## Links

- [[Galatiq Case]]  
- [[Invoice Intake]]  
- [[Maker Checker Agents]]  
- [[Segregation of Duties]]  
- [[Home]]  
- Spine: `_bmad-output/.../ARCHITECTURE-SPINE.md`
