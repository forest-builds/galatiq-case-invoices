---
tags: [topic, tooling, gitnexus]
---

# GitNexus Code Graph

Structural knowledge graph of **this repo’s code** (calls, clusters, execution flows). Complements the intentional [[Home|vault graph]] — different job.

## Split

| Graph | Holds | Query with |
|-------|--------|------------|
| [[Home\|Obsidian vault]] | Why, decisions, open loops, weekly synthesis | Read notes / `[[wikilinks]]` |
| **GitNexus** | What calls what, blast radius, processes | MCP `impact`, `context`, `query`, CLI |

## Status (this machine)

- Package: `gitnexus@1.6.9` at `~/.local/bin/gitnexus` (user npm prefix — global `/usr/local` was not writable).
- Indexed repo path: `…/Desktop/cases/galatiq-case-invoices`  
- Last index (seed): **916 nodes · 1,753 edges · 29 clusters · 76 flows**  
- Config: repo `.gitnexusrc` with `skipAgentsMd: true` (protects root `AGENTS.md`).
- Index dir: `.gitnexus/` (gitignored).

## Agent usage

1. Before multi-file refactors: `impact` / `context` on the target symbol.  
2. Before commit: `detect_changes` when available.  
3. After large merges or symbol moves: `gitnexus analyze --skip-agents-md`.  
4. Worktrees/other clones: **re-analyze in that path** — index is path-bound.

MCP server id: **`gitnexus`** (Grok `~/.grok/config.toml`, Claude, Cursor, Codex).

## Hooks (freshness)

Already installed for **Claude Code** (and Grok may inherit via `~/.claude/settings.json` compat):

- **PreToolUse** — graph-enrich Grep/Glob/Bash searches  
- **PostToolUse** — after `git commit|merge|…`, **notify** if index is stale; does **not** auto-run full `analyze` (by design)

Full auto reindex on every commit is **optional** (`git post-commit` background script) — see root `AGENTS.md` § “Keeping the index fresh”. Default recommendation: keep notify + agent reindex, not silent full rebuild every keystroke.

## Not for

- Business thesis / SoD story → [[Segregation of Duties]]  
- Build cost tracking → [[Build Efficiency Tracking]]  
- Replacing pytest golden matrix  

## Links

- [[Galatiq Case]]  
- [[Invoice Intake]]  
- [[Deterministic vs Agentic]]  
- [[Maker Checker Agents]]  
- [[Home]]  
- Repo brief: `AGENTS.md`  
- Upstream: https://github.com/abhigyanpatwari/GitNexus
