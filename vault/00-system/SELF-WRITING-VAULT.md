# Self-Writing Vault — 8 Rules

This vault is a **working archive**, not a guilt warehouse. Agents (Claude, Grok, Codex) and humans share the same rules.

## 1. Voice beats keyboard

Notes that require typing don't get made. Dumps (voice transcript, one-liner, paste) go into [[inbox]]. Filing is the agent's job.

## 2. One inlet, many outlets

**Exactly one dump folder:** `inbox/`.  
Claude/Grok/Codex build `topics/`, `projects/`, `people/`, and backlinks from it.  
If you have 14 places to put a note, you'll put it nowhere.

## 3. Morning belongs to the agent. Night belongs to you

When asked to **file inbox** / **morning pass** / **vault digest**:

1. Read everything new under `inbox/` (except already-handled markers).
2. Leave `inbox/raw/` untouched (see rule 4).
3. Create/update notes in `topics/`, `projects/`, `people/`, `processed/`.
4. Add `[[wikilinks]]` into the existing graph.
5. Write a short digest into today's `daily/YYYY-MM-DD.md`.

You open the laptop and find yesterday already mapped.

## 4. The raw/ folder is sacred

**Never edit** `inbox/raw/`. Not humans. Not agents.  
It's unfiltered voice with date + context — a geological layer.  
Rewrites land in `processed/` only.

## 5. The backlink matters more than the note

A note with no connections is just a file.  

**Agent rule:** every new or filed note gets:

- **≥ 3** `[[backlinks]]` to existing notes, and  
- **≥ 1** link to an older / foundational note when the graph has history (for this case vault: link to [[Home]], [[Galatiq Case]], or a core topic).

Prefer densifying the graph over creating orphan dumps.

## 6. The Sunday synthesis is the only thing you'll actually reread

Once a week (or when asked **weekly synthesis**), write:

`weekly-synthesis/YYYY-Www.md`

Include: recurring themes, contradictions in your own thinking, half-made promises, open hypotheses. One file. Actually re-readable.

## 7. Context into every session

Every new agent session **loads vault context** before coding (see [[AGENT-PROTOCOL]] and repo-root `AGENTS.md`):

- What you're working on now  
- Open hypotheses  
- Last decisions / last daily digest  

Don't start from "hi, what is this repo?"

## 8. The graph is the vault's pulse

- Growing nodes **and** rising link density → vault is alive.  
- Files piling up with no links → warehouse mode; stop and densify.  

Look at Obsidian Graph once a month. It's the only metric that matters.

---

Related: [[AGENT-PROTOCOL]] · [[Home]] · [[Galatiq Case]]
