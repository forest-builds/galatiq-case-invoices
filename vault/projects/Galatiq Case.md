---
tags: [project, active]
status: active
---

# Galatiq Case

Working multi-agent invoice pipeline for the Galatiq assessment. Repo is the deliverable; this note is the **living project node**.

Builder: [[Forest Coon]].

## One-line thesis

Automating a broken process is not enough — fix [[Segregation of Duties]] so money never moves on one unchecked judgment. See [[Maker Checker Agents]].

## Stack (pointer)

Hexagonal: `backend/core/` + ports; adapters under `backend/adapters/` for parse / MCP DB / reasoning / payment. Five agents. Offline-first reasoning. Details: repo `AGENTS.md` and `_bmad-output/`.

## Design pillars

- [[Deterministic vs Agentic]] — stock, math, parse = code; approve/escalate = judgment  
- [[Invoice Intake]] — txt/csv/json/xml/pdf/xlsx + sniff + OCR + quarantine  
- Fail closed: unreadable/unknown never pays  

## Open loops

- [[Build Efficiency Tracking]] — measure time/$ across Grok · Claude · Codex to production-shaped prototype  
- Optional: live Tesseract on PATH for full OCR e2e  
- Optional: email container (`.eml`) — deferred, not boiling ocean  

## Tooling

- Intent graph: this vault  
- Code graph: [[GitNexus Code Graph]] (`gitnexus analyze` / MCP)  

## Hypotheses `#hypothesis`

1. Case differentiator is SoD (ledger + QA), not prettier extraction.  
2. Content sniff + OCR is enough intake for demo; EDI/UBL only if portfolio demands.  

## Decisions (recent)

- Five agents including QA/Critic (not four).  
- Custom local MCP SQLite server (not third-party with SQLi history).  
- Non-USD escalates; no fake FX.  
- XLSX + MIME sniff + PDF OCR above brief.  
- After moving implementation into `backend/` and UI into `frontend/`, keep root `main.py` as the public CLI shim so case commands, tests, and [[Maker Checker Agents]] demo flow do not drift from [[Home]] / [[GitNexus Code Graph]] anchors.

## Links

- [[Home]]  
- [[Segregation of Duties]]  
- [[Deterministic vs Agentic]]  
- [[Invoice Intake]]  
- [[Maker Checker Agents]]  
- [[Build Efficiency Tracking]]  
- Daily: [[2026-07-13]]
- Week: [[2026-W28]]  
- Raw origin: `inbox/raw/2026-07-10-thoughts-unfiltered.md`  

## Repo paths

- CLI: `main.py` shim + `backend/main.py`  
- Graph: `backend/core/graph.py`  
- Parsers: `backend/adapters/parsers/`  
- Golden tests: `tests/fixtures/expected_outcomes.py`
