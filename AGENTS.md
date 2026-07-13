# AGENTS.md — Galatiq Invoice Pipeline

You are working on a **Galatiq case assessment**: a multi-agent system that automates messy invoice processing for a PE-backed manufacturer losing ~$2M/year. This file is loaded by **Grok CLI, Claude Code, Codex, and similar harnesses**. Optimize for that shared context.

## Mission (read this first)

This is **not** “extract fields faster.” The core business story is **segregation of duties**: the same person shouldn’t control both invoicing and payment, and money must never move on one unchecked judgment.

Every design choice should reinforce:

1. **Facts are deterministic** (parse, stock, math, duplicates) — never LLM arithmetic.
2. **Judgment is agentic** (approve / reject / escalate) — and **maker-checked** (Approval + QA/Critic).
3. **Fail closed on unreadable / unknown sources** — quarantine or reject; never pay garbage.

Prefer a working, testable prototype over slides or over-architecture.

## Knowledge graph (Obsidian vault) — load this every session

The project’s **second brain** lives in **`vault/`**. Open that folder as an Obsidian vault (File → Open vault). Notes use `[[wikilinks]]`; Graph view is the pulse.

Full ops: `vault/00-system/AGENT-PROTOCOL.md`. Full rules: `vault/00-system/SELF-WRITING-VAULT.md`.

### Session start (mandatory for non-trivial work)

Read, in order:

1. `vault/Home.md` — map of content  
2. `vault/projects/Galatiq Case.md` — active project node  
3. Latest `vault/daily/YYYY-MM-DD.md`  
4. Latest `vault/weekly-synthesis/YYYY-Www.md` if present  
5. `vault/00-system/AGENT-PROTOCOL.md` when filing or synthesizing  

Then act as if you already know open loops and last decisions — do not burn the session re-deriving the case from zero.

### Self-Writing Vault (8 rules) — summary

1. **Voice beats keyboard** — dumps beat perfect notes.  
2. **One inlet** — only `vault/inbox/` for raw captures.  
3. **Morning = agent** — on `file inbox` / `morning pass` / `vault digest`: file inbox → link graph → daily digest.  
4. **`inbox/raw/` is sacred** — never edit; rewrite only into `processed/`.  
5. **Backlinks > notes** — every new/filed note gets **≥3** `[[wikilinks]]` plus a foundation link (`Home`, `Galatiq Case`, or core topic).  
6. **Sunday synthesis** — one re-readable `weekly-synthesis/YYYY-Www.md` per week.  
7. **Context every session** — this section + vault load above.  
8. **Graph is the pulse** — densify links if orphans accumulate.

### Folder map (where things go)

| Path | Role | Agent may |
|------|------|-----------|
| `vault/inbox/` | Only human dump inlet | Read; mark filed; don’t delete without ask |
| `vault/inbox/raw/` | Sacred unedited layer | **Read only — never mutate** |
| `vault/processed/` | Cleaned rewrites of raw | Create / edit |
| `vault/topics/` | Concept nodes | Create / edit (prefer update over duplicate) |
| `vault/projects/` | Active work (esp. `Galatiq Case.md`) | Create / edit |
| `vault/people/` | Humans / stakeholders | Create / edit |
| `vault/daily/` | Session digests `YYYY-MM-DD.md` | Create / edit |
| `vault/weekly-synthesis/` | Sunday re-read `YYYY-Www.md` | Create / edit |
| `vault/00-system/` | Protocol + templates | Edit only when improving protocol (rare) |
| `vault/Home.md` | MOC / foundation | Update when structure or active nodes change |

### When to write into the vault

| Event | Action |
|-------|--------|
| Non-trivial product/architecture decision | Update `projects/Galatiq Case.md` and/or a `topics/` note with `[[links]]` |
| Human dump / voice / paste | User drops into `inbox/` (or `inbox/raw/`); agent files on request |
| End of meaningful session | Bullet on today’s `daily/YYYY-MM-DD.md` |
| Inbox triggers (`file inbox`, `morning pass`, `vault digest`) | File inbox → densify links → daily digest |
| Weekend / `weekly synthesis` | Write `weekly-synthesis/YYYY-Www.md` |
| Build cost/time process notes | Update `topics/Build Efficiency Tracking.md` |

Do **not** paste large code into the vault; link repo paths in backticks (e.g. `` `backend/core/agents/validation.py` ``). Never put secrets in vault notes.

### How to update the vault (agent checklist)

Use this whenever you make a non-trivial decision or close a meaningful session. Prefer **editing an existing note** over spawning a near-duplicate.

1. **Pick the right note**
   - Project thesis / open loops / recent decisions → `vault/projects/Galatiq Case.md`
   - Cross-cutting concept → matching file under `vault/topics/`
   - Session trail → `vault/daily/YYYY-MM-DD.md` (create if missing)
   - Raw human dump → leave `inbox/raw/` untouched; rewrite meaning into `processed/` + topics/projects

2. **Write short, linked prose**
   - Bullet decisions and open loops; no essay dumps of source code
   - Every new or filed note needs **≥3** `[[wikilinks]]` **and** a foundation link to `[[Home]]`, `[[Galatiq Case]]`, or a core topic
   - Keep frontmatter tags if the note already has them (`tags:`, `status:`, `date:`)

3. **Inbox filing pass** (triggers: `file inbox`, `morning pass`, `vault digest`)
   - For each new file under `inbox/` (not already filed):
     - `inbox/raw/*` → **copy meaning** into `processed/` + `topics/`/`projects/`; never edit raw
     - other inbox captures → file into `topics/` | `projects/` | `people/`
     - ensure ≥3 wikilinks + foundation link
     - append a bullet under `## Filed today` (or `## Session log`) on today’s daily note
     - non-raw captures: add a one-line `filed → path` footer

4. **Daily digest** (end of meaningful session)
   - Path: `vault/daily/YYYY-MM-DD.md`
   - Add 1–5 bullets: what changed, decisions, open loops left
   - Link at least `[[Home]]` and `[[Galatiq Case]]`

5. **Weekly synthesis** (weekend / on ask)
   - Path: `vault/weekly-synthesis/YYYY-Www.md`
   - Themes, contradictions, half-promises, graph pulse, next-week focus
   - Link `[[Home]]` and `[[Galatiq Case]]`

6. **Graph hygiene**
   - If you create a new topic/project note, also add it under the right section of `vault/Home.md`
   - Orphans = warehouse mode; densify links before adding more files

7. **Definition of done for vault-touching work**
   - Decision is findable from `[[Galatiq Case]]` or a topic within one hop
   - Today’s daily has a bullet if the session mattered
   - No secrets; no large code blocks; no edits under `inbox/raw/`

## Code knowledge graph (GitNexus) — structural awareness

**Intent graph** = `vault/` (why, decisions, open loops).  
**Code graph** = **GitNexus** (calls, blast radius, processes). Use both.

### When to use GitNexus

| Situation | Prefer |
|-----------|--------|
| Multi-file edit, rename, refactor | GitNexus `impact` / `context` / `rename` **before** editing |
| “What breaks if I change X?” | `impact` on symbol |
| Unfamiliar module | `query` / `context` / process traces |
| Pre-commit risk | `detect_changes` |
| Why we chose SoD / open product loops | **Vault**, not GitNexus |

### Commands (local index)

```bash
# PATH should include user-local bin if installed with --prefix ~/.local
export PATH="$HOME/.local/bin:$PATH"

gitnexus analyze --skip-agents-md   # re-index after large code changes (this repo)
gitnexus status                     # is the index stale?
gitnexus impact make_validation_node
gitnexus list
```

- Index lives in **`.gitnexus/`** (gitignored). Config: **`.gitnexusrc`** (`skipAgentsMd: true` so this file is not overwritten).
- MCP server name: **`gitnexus`** (stdio: `gitnexus mcp`). Configured for Grok (`~/.grok/config.toml`), Claude Code, Cursor, Codex when setup has been run.
- If you work in a **worktree** or other clone, re-run `gitnexus analyze` in that tree — indexes are path-bound.

### Keeping the index fresh (hooks — what exists vs what we skip)

**Documented behavior (read this):** full re-index is **not** fully automatic, on purpose.

| Mechanism | Installed? | What it does |
|-----------|------------|--------------|
| **Claude Code hooks** (`~/.claude/settings.json` → `~/.claude/hooks/gitnexus/`) | Yes (via `gitnexus setup`) | **PreToolUse** (Grep/Glob/Bash): enrich searches with graph context. **PostToolUse** (Bash): after successful `git commit\|merge\|rebase\|cherry-pick\|pull`, if HEAD ≠ last indexed commit → **inject a stale-index notice** telling the agent to run `gitnexus analyze`. Does **not** spawn a full analyze itself (blocking / DB-lock risk). |
| **Grok** | MCP yes; hooks via Claude compat if enabled | Same Claude hooks may load when Grok scans `~/.claude/settings.json` (default compat). Confirm with `/hooks`. Not a separate Grok-specific reindexer. |
| **Cursor / Codex** | MCP + skills (setup); Cursor hooks may need manual enable per GitNexus docs | Prefer MCP `detect_changes` / CLI `status` before big refactors. |
| **Git `post-commit` auto-analyze** | **Not installed** | Optional; see below. |

**Agent duty when you see a stale-index notice:** run  
`gitnexus analyze --skip-agents-md`  
in the repo root (or the worktree you’re in), then continue. Do not ignore repeated staleness if you are doing structural edits.

**Why we don’t auto-run analyze on every edit**

- Full index is multi-second (tens of seconds on larger trees); sync hooks would freeze the agent.
- GitNexus authors deliberately only *notify* after git mutations to avoid lock/corruption races with the MCP server.
- Mid-edit reindex is wasteful; **commit / merge / pull** is the right freshness boundary.

**Optional true auto-update (not on by default)** — if you want the graph to rebuild in the background after every commit, install a local git hook yourself (do not commit secrets; hook is machine-local):

```bash
# From repo root — optional
cat > .git/hooks/post-commit <<'EOF'
#!/bin/sh
export PATH="$HOME/.local/bin:$PATH"
command -v gitnexus >/dev/null 2>&1 || exit 0
# Non-blocking; skipAgentsMd keeps AGENTS.md ours
(gitnexus analyze --skip-agents-md >/dev/null 2>&1 &)
EOF
chmod +x .git/hooks/post-commit
```

Tradeoff: ~extra CPU after every commit; fine for this small prototype. Prefer the **notify + agent reindex** path for multi-model days so you control when the graph burns cycles.

**Do not** add SessionStart full reindex — too slow for every chat open.

### MCP tools (names vary slightly by version)

`list_repos`, `query`, `context`, `impact`, `trace`, `detect_changes`, `check`, `rename`, `cypher`, plus map/shape tools when relevant.

**Do not** use GitNexus as a substitute for pytest or architecture invariants — it complements them.

## Stack at a glance

| Layer | Location | Notes |
|-------|----------|--------|
| Domain + graph | `backend/core/` | Hexagonal core; **no** direct I/O |
| Ports | `backend/core/ports.py` | `InvoiceSourcePort`, `InventoryLedgerPort`, `ReasoningPort`, `PaymentPort` |
| Agents | `backend/core/agents/` | Ingestion → Validation → Approval → QA/Critic → Payment |
| Adapters | `backend/adapters/` | parsers, mcp_db, reasoning (grok/offline), payment mock |
| MCP SQLite server | `backend/mcp_server/` | Only DB access path (parameterized tools) |
| CLI | `main.py` | Public shim; implementation lives in `backend/main.py` |
| Web UI | `frontend/` | FastAPI driving adapter + React UI |
| Fixtures | `data/invoices/` | Mixed clean + adversarial samples |
| Specs / decisions | `_bmad-output/` | Architecture spine, reviews, implementation spec |
| Intent knowledge graph | `vault/` | Obsidian Self-Writing Vault (wikilinks + Graph) |
| Code knowledge graph | `.gitnexus/` | GitNexus index (local; re-run `gitnexus analyze`) |
| BMAD tooling | `_bmad/`, `.agents/skills/` | Local; often gitignored machinery |

**Python ≥ 3.13.** Package manager: **uv**.

## Commands (do these, don’t invent)

```bash
uv sync
uv run python main.py --invoice_path=data/invoices/invoice_1003.txt
uv run python main.py --all --offline          # full batch, no API key
uv run python main.py --resolve=INV-XXXX --decision=approve|reject
uv run pytest tests/ -v
gitnexus analyze --skip-agents-md              # refresh code graph after big edits
```

- **Offline is first-class**, not a fallback: no `XAI_API_KEY` → deterministic `OfflineReasoningAdapter` behind the same `ReasoningPort`.
- With key: set `XAI_API_KEY` (optional `XAI_MODEL`, default often `grok-4`).
- Exit codes: `0` approve · `1` reject · `2` escalate_to_human · `3` error.
- Runtime DB: `inventory.db` (seeded on first run). Pytest uses **fresh temp DBs** — not the same as `main.py --all` cumulative inventory.

Optional system dep for PDF OCR: **Tesseract** on `PATH` (`brew install tesseract`), or `TESSERACT_CMD`. Live OCR test skips if missing.

## Architecture invariants (do not break)

Pinned in `_bmad-output/planning-artifacts/architecture/.../ARCHITECTURE-SPINE.md`. Short form:

1. **Hexagonal** — core depends only on ports; adapters implement I/O.
2. **Five agents** — Ingestion, Validation, Approval, **QA/Critic**, Payment. QA is not optional.
3. **Ingestion** — deterministic parse → `RawExtraction` → map to `Invoice`. No free-form LLM extraction of the whole document. Repair is targeted fields only (capped).
4. **Parsers never build `Invoice`** — only `RawExtraction` (`backend/adapters/parsers/`).
5. **DB only via MCP** — no raw `sqlite3` from agents/core.
6. **Math & stock facts** — plain Python tools; findings are data, not opinions.
7. **QA is tighten-only** — may concur, tighten (approve→escalate, escalate→reject), or revise; never loosen.
8. **CRITICAL floor** — never silently auto-approve when CRITICAL findings exist (enforced in code, tested with a bad stub).
9. **Money** — `Amount{value, currency}`; non-USD escalates (no fake FX).
10. **Payment** — idempotent ledger finalize + provider key; refuse double-pay.

### Intake / parsers (current production-minded behavior)

- Formats: **txt, csv, json, xml, pdf, xlsx** (+ content sniff; extension is fallback).
- PDF: native text first; if thin/empty → **OCR** (pypdfium2 + tesseract) → else `SOURCE_UNREADABLE`.
- Unknown payload → `source_format=quarantine` + CRITICAL finding (batch continues, fail closed).
- Shared line parser: `backend/adapters/parsers/txt.py` (PDF/OCR text reuses it).

When changing parsers: update `tests/test_parser_robustness.py` and golden matrix if outcomes change (`tests/fixtures/expected_outcomes.py`).

## Where to change what

| Task | Start here |
|------|------------|
| New invoice format | `backend/adapters/parsers/` + `_detect.py` registry + fixture + tests |
| Validation rules / findings | `backend/core/agents/validation.py` |
| Decision policy (offline mirror) | `backend/adapters/reasoning/offline.py` **and** keep Grok prompts aligned |
| Graph topology / loops | `backend/core/graph.py` |
| Domain shapes | `backend/core/domain.py` (spine-pinned fields — don’t casually add) |
| DB tools | `backend/mcp_server/server.py` + `backend/adapters/mcp_db/` |
| CLI / reports | `main.py` shim + `backend/main.py` implementation |

Prefer **small, reversible diffs**. Don’t rewrite the hexagonal layout for a local fix.

## Testing expectations

- Default: `uv run pytest tests/ -q` before claiming done.
- Golden matrix: one expected decision per fixture file; duplicate path is a dedicated sequential test.
- Prefer offline reasoning in tests (deterministic).
- Do not treat `main.py --all` outcomes as identical to isolated golden tests (shared depleted inventory).

## Multi-tool collaboration (Grok / Claude / Codex)

You may be one of several agents working this case. Be a good collaborator:

- **Read before write** — especially `backend/core/domain.py`, `backend/core/ports.py`, spine, and existing parser tests.
- **Don’t thrash architecture** — extend adapters; don’t invent a second orchestration framework.
- **Leave a short trail** in the **vault** (linked notes) and/or commit messages if you change behavior evaluators care about (decision policy, formats, SoD).
- **Cost/time awareness** — prefer offline pytest and targeted files over full Grok runs for parser/math work; use live LLM only for judgment-path changes. Track process ideas in vault topic `Build Efficiency Tracking`.
- **No secrets** — never commit API keys; use env vars.
- **Shared intent graph** — all tools write the same `vault/` so the next model starts warm (Rule 7).
- **Shared code graph** — GitNexus MCP is global; keep the index fresh with `gitnexus analyze` after large structural edits.

## Docs map

| Doc | Use |
|-----|-----|
| `vault/Home.md` | Knowledge graph entry (Obsidian) |
| `vault/00-system/SELF-WRITING-VAULT.md` | 8 rules |
| `vault/00-system/AGENT-PROTOCOL.md` | Filing / synthesis ops |
| `README.md` | Case brief (top) + candidate implementation notes (bottom) |
| `docs/architecture-diagram.md` | Ports/adapters picture |
| `docs/product-flow.md` | Agent journey |
| `docs/prod-notes.md` | Short evaluator-facing production gaps |
| `_bmad-output/.../ARCHITECTURE-SPINE.md` | Source of truth for code invariants |
| `_bmad-output/implementation-artifacts/spec-invoice-pipeline.md` | Build contract |

## Definition of done (for a change)

1. Behavior matches architecture invariants (or spine is updated deliberately).
2. Tests green (`pytest`); golden matrix updated if outcomes intentionally change.
3. Fail-closed behavior preserved for unreadable/unknown sources and payment.
4. No new direct DB/LLM/file I/O inside `core/` agents.
5. Non-trivial decisions reflected in `vault/` with real `[[backlinks]]` (not an orphan file).

## Voice

Be concrete, business-aware, and shipping-minded. When recommending a change, say **what breaks if we don’t**, and **what stays out of scope**.
