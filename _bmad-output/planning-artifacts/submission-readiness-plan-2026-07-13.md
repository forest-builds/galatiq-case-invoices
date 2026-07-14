# Submission Readiness Plan — Close Every Known Deduction

**Date:** 2026-07-13
**Author:** John (PM), from the 2026-07-13 submission-readiness audit (score: 89/100, verdict: READY AFTER MINOR FIXES)
**Goal:** Zero known deductions before the repo link is sent. Not "more features" — the audit confirmed the system is complete against the brief. Every remaining point lives in presentation, two small consistency defects, and one control-claim gap.
**Budget:** ≤ 4 focused hours, then stop. Everything outside this plan is explicitly out of scope.

---

## Why this plan and not more

The audit mapped each lost point to a cause:

| Deduction | Points at stake | Root cause |
|---|---|---|
| Documentation & evaluator experience | 4 | README typos, duplicated Observability section, missing `uv` prerequisite, two small doc inaccuracies |
| Functional correctness | 2 | Pending-count mismatch visible in default demo; QA tighten-only not code-clamped |
| Architecture judgment | 1 | Same tighten-only gap |
| Security/controls | 1 | Same gap ("cannot weaken an existing control" is prompt-enforced above the CRITICAL floor) |
| Testing | 2 | No HTTP-level FastAPI test; no test covering the two defects above |
| Requirements coverage | 1 | Live Grok call unverified (accepted — brief permits keyless; do not spend the key to chase this) |

Every story below traces to one of these rows. Anything that doesn't trace to a row is cut.

---

## Sprint: one pass, ordered. Stop at the cut line if time runs short.

### S1 — README corrections (P0 · ~30 min · closes the presentation deduction)

All edits in `README.md`. Preserve voice and structure; these are corrections, not rewrites.

**Acceptance criteria:**
1. Opening paragraphs (lines 5–7): fix `appraoch→approach`, `agnetic→agentic`, `tecniques→techniques`, `locall→locally`, `fontend→frontend`, `segretaion of dutueis→segregation of duties`, `batch process→batch processing`, `poc→PoC` (both occurrences, incl. line 28), `fast api→FastAPI`; remove trailing whitespace on line 7.
2. Line 21: `wiht→with`. Line 47: `sepcified→specified`. Line 52: "Every fact … — are calculated" → "…is calculated" with matched em-dashes.
3. Exactly **one** Observability section remains, at `##` level (keep the newer prose version; delete the older paragraph so no `#`-level heading exists mid-document).
4. A prerequisites line exists under Key Commands: requires `uv` and `make`; Python 3.13 handled by uv; **no Node needed** (web build committed); Tesseract optional.
5. Line ~195: `db/seed.py` → `backend/db/seed.py`.
6. `.env` note gains one clause: `make demo` reads the **shell** variable to pick live mode — `export XAI_API_KEY=…` to see live reasoning in the demo; `.env` alone covers `make run` and `make ui`.
7. The brief divider is retitled (e.g. `## Original Assignment Brief (unedited, for reference)`) so the brief's own `## Submission` heading can't be confused with the submission's opening section.
8. One sentence near Key Commands notes that batch outcomes differ from the brief's scenario table because inventory depletes across the batch (pointer to the Testing paragraph that already explains it).

**Verification:** render the README on GitHub (or `grep -n "^# " README.md` shows only the title); read the opening aloud once.

### S2 — QA tighten-only clamp (P1 · ~30 min incl. test · converts the core control claim to code-enforced)

**Change:** in `backend/core/agents/qa_critic.py`, when `verdict.action == "tighten"` (or any non-revise verdict carrying a decision), clamp the effective decision so it is never looser than the draft, using the existing `_TIGHTNESS` ordering from the offline adapter (move/share the ordering rather than duplicating it). Audit-log the clamp when it fires (mirror the existing `critical_floor_override` event pattern).

**Acceptance criteria:**
1. A hostile-stub test (same pattern as `test_critical_floor_override`) drafts `escalate_to_human` with WARNING-only findings, returns a "tighten"-to-`approve` verdict, and asserts the final decision is still `escalate_to_human`.
2. Existing 107 tests still pass.
3. README line ~49 ("it cannot weaken an existing control") is now literally true in code — no wording change needed.

### S3 — Escalation-report pending-count fix (P1 · ~30 min incl. test · removes the visible 6-vs-5 demo inconsistency)

**Change:** in `backend/core/analysis.py`, rows with `paid=1` and no `pre_resolution_state` are no longer counted as `pending` (introduce a third status such as `superseded` / `paid_duplicate_flag`, or exclude from `pending_count` with a distinct label in the records table).

**Acceptance criteria:**
1. After `make demo` on a fresh DB, the escalation report's pending count equals the inbox count (5 = 5), and INV-1004 renders with an explanatory status rather than an unresolvable `pending`.
2. Unit test in `tests/test_analysis.py` covering the paid-then-escalation-overwritten row shape.
3. `--inbox` behavior unchanged.

### S4 — Demo output noise (P2 · ~20 min · polish, do only after S1–S3 are green)

**Change:** stop the MCP server subprocess's `INFO Processing request of type CallToolRequest` lines from interleaving with the Rich panels (raise that logger's level in the server process, or filter in the client's spawn env).

**Acceptance criteria:** `make demo` output shows agent/pipeline log lines and panels only; `logs/pipeline.jsonl` still captures pipeline events; no test changes needed.

### S5 — FastAPI smoke test (P2 · ~20 min)

**Change:** one `TestClient` test hitting `/api/status`, `/api/invoices`, and a `POST /api/run` against a temp DB, asserting shape + 200s.

**Acceptance criteria:** proves the HTTP layer wiring (routing, serialization, error mapping) — the one integration seam the suite currently skips.

--- **CUT LINE** — everything below is optional; skip without regret ---

### S6 — AGENTS.md vault reference (P2 · ~5 min)
Note in AGENTS.md that `vault/` is a local, git-ignored working aid not present in clones (or drop the "mandatory" phrasing).

---

## Final gate (mandatory, ~20 min — this is the actual submission step)

1. `make check` — expect 107+ passed (plus the 2–3 new tests), 1 skipped.
2. Fresh `git clone` → `make demo` → confirm inbox/report counts now agree.
3. `make ui` → load dashboard, run one invoice, resolve it.
4. Commit (including the currently-dirty `Makefile`/`README.md`), push to `origin/main`.
5. On github.com: README renders correctly (one Observability section, headings sane), repo is **public**, `.env` absent (already verified ignored + never in history — just confirm).

## Explicitly out of scope (scope guard — do not do these before submission)

- No new agents, providers, model routing, Postgres, Langfuse, Docker, auth, or deployment.
- No README restructuring beyond the listed corrections; no tone changes.
- No renaming of `make test` (muscle-memory risk the night before ships; `make help` already explains it).
- No spending the live Grok key to "verify" the online path — the brief permits keyless operation and the fallback seam is tested.
- No refactors of passing code. A green build the evaluator can run beats an elegant diff they never see.

## Definition of done

Every audit deduction that is within our control has a closed story; `make check` green in a clean clone; pushed; README renders clean on GitHub. At that point the honest expected evaluator score is the audit's post-fix estimate (~88–92) with **zero known causes for markdown** — which is the strongest position "100/100" can actually mean.
