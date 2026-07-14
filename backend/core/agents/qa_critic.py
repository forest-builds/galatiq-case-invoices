"""QA/Critic agent (AD-2, AD-7, AD-16). Adversarially reviews Approval's
draft. Tighten-only: may concur, tighten, or bounce back to Approval with
a CritiqueNote -- never loosens a decision. Enforces the code-level floor
(a CRITICAL finding can never result in silent auto-approve) and the
2-round cap-exhaustion rule (forces escalate_to_human unconditionally).
"""

from __future__ import annotations

import logging

from backend.core.domain import ApprovalDecision, GraphState, _DECISION_TIGHTNESS
from backend.core.errors import ReasoningError
from backend.core.ports import InventoryLedgerPort, QAVerdict, ReasoningPort

logger = logging.getLogger(__name__)

_TERMINAL_STAGE = {"approve": "payment", "reject": "rejected", "escalate_to_human": "escalated"}

_MAX_REVISION_ROUNDS = 2


def make_qa_node(reasoning: ReasoningPort, offline: ReasoningPort, ledger: InventoryLedgerPort):
    def qa(state: GraphState) -> dict:
        assert state.invoice is not None and state.approval_decision is not None
        draft = state.approval_decision

        try:
            verdict = reasoning.critique(state.invoice, state.findings, draft)
        except ReasoningError as exc:
            logger.warning("qa_critic: online reasoning failed (%s), falling back to offline", exc)
            ledger.append_audit_log(
                state.invoice.invoice_number,
                "reasoning_fallback",
                f"Online reasoning failed at QA round {draft.round}: {exc}",
            )
            verdict = offline.critique(state.invoice, state.findings, draft)

        has_critical = any(f.severity == "CRITICAL" for f in state.findings)
        effective_decision = draft.decision if verdict.action == "revise" else verdict.decision
        if has_critical and effective_decision == "approve":
            logger.warning("qa_critic: overriding approve->escalate_to_human, CRITICAL finding present")
            ledger.append_audit_log(
                state.invoice.invoice_number,
                "critical_floor_override",
                "CRITICAL finding present; code-enforced floor overrode approve to escalate_to_human",
            )
            verdict = QAVerdict(action="tighten", decision="escalate_to_human")

        if verdict.action == "revise":
            if state.qa_revision_count >= _MAX_REVISION_ROUNDS:
                logger.warning("qa_critic: revision cap reached without concurrence, forcing escalate_to_human")
                ledger.append_audit_log(
                    state.invoice.invoice_number,
                    "qa_cap_exhausted",
                    f"{_MAX_REVISION_ROUNDS}-round revision cap reached without QA concurrence; "
                    "forcing escalate_to_human per AD-7",
                )
                final = ApprovalDecision(
                    decision="escalate_to_human",
                    rationale=(
                        f"QA and Approval could not converge after {_MAX_REVISION_ROUNDS} revision rounds. "
                        f"Approval's last draft: {draft.rationale}"
                    ),
                    round=draft.round,
                )
                return {"approval_decision": final, "stage": "escalated"}

            logger.info("qa_critic: bouncing back to approval (round %d)", state.qa_revision_count + 1)
            return {
                "critique_note": verdict.critique_note,
                "qa_revision_count": state.qa_revision_count + 1,
                "stage": "approval",
            }

        final_decision = draft.decision if verdict.action == "concur" else verdict.decision
        assert final_decision is not None
        if _DECISION_TIGHTNESS[final_decision] < _DECISION_TIGHTNESS[draft.decision]:
            # Tighten-only invariant (AD-7): a verdict is never allowed to
            # move the decision to a looser point than Approval's own
            # draft, no matter what the reasoning adapter returned (a
            # hostile/buggy online adapter could claim action="tighten"
            # while actually loosening). Equal tightness -- the normal
            # "concur" case -- does not trip this; only strictly looser.
            logger.warning(
                "qa_critic: verdict attempted to loosen %s->%s, clamping to draft decision",
                draft.decision,
                final_decision,
            )
            ledger.append_audit_log(
                state.invoice.invoice_number,
                "tighten_only_violation_clamped",
                f"Reasoning adapter returned verdict.action={verdict.action!r} with "
                f"decision={final_decision!r}, which is looser than Approval's draft "
                f"decision={draft.decision!r}; tighten-only invariant (AD-7) enforced "
                "the draft decision instead.",
            )
            final_decision = draft.decision
        final = ApprovalDecision(decision=final_decision, rationale=draft.rationale, round=draft.round)
        stage = _TERMINAL_STAGE[final_decision]
        logger.info("qa_critic: verdict=%s final_decision=%s", verdict.action, final_decision)
        return {"approval_decision": final, "critique_note": None, "stage": stage}

    return qa
