# Agent Protocol — Vault Operations

For Grok, Claude Code, Codex, and any MCP-connected agent. Repo-root `AGENTS.md` points here.

## Session start (Rule 7)

Before non-trivial work, read:

1. [[Home]] — map of content  
2. [[Galatiq Case]] — active project node  
3. Latest file in `daily/` (by date name)  
4. Latest file in `weekly-synthesis/` if present  
5. Open items under tags `#open` / `#hypothesis` (search if needed)

Summarize in one short block to yourself: **active work, open loops, last decision.**

## Inbox filing pass (Rules 2–5)

Trigger phrases: `file inbox`, `morning pass`, `vault digest`, `process inbox`.

```
for each new file in inbox/ (not under raw/ already filed):
  - if under inbox/raw/: COPY meaning into processed/ + topics/projects; NEVER mutate raw
  - else: treat as capture; file into topics/ | projects/ | people/
  - ensure ≥3 [[wikilinks]] + link to a foundation note
  - append a bullet to daily/YYYY-MM-DD.md under "## Filed today"
  - leave a one-line "filed → path" footer on the inbox capture if it's not raw
```

Raw stays immutable. Prefer updating existing topic notes over spawning near-duplicates.

## Weekly synthesis (Rule 6)

Trigger: `weekly synthesis`, `sunday synthesis`, or weekend maintenance.

Write `weekly-synthesis/YYYY-Www.md` with:

- Themes (with links)  
- Contradictions  
- Half-promises / todos  
- Graph pulse: new notes count, notable new links  
- Next week's focus  

Link the week to [[Home]] and [[Galatiq Case]].

## Coding work and the vault

- Product/architecture decisions → note under `topics/` or update [[Galatiq Case]] with `[[links]]`.  
- Do not dump large code into the vault; link to paths: `` `core/agents/validation.py` ``.  
- Build efficiency / cost-time tracking ideas → [[Build Efficiency Tracking]].  
- Never commit secrets into vault notes.

## Sacred paths

| Path | Agent may |
|------|-----------|
| `inbox/raw/` | **Read only** |
| `inbox/` (non-raw) | Read; mark filed; prefer not to delete without ask |
| `processed/`, `topics/`, `projects/`, `people/`, `daily/`, `weekly-synthesis/` | Create and edit |
| `00-system/` | Edit only when improving protocol (rare) |

## Open in Obsidian

Open folder: **`vault/`** as the vault root (File → Open vault).  
Graph view is the pulse (Rule 8).

---

[[SELF-WRITING-VAULT]] · [[Home]]
