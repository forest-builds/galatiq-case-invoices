"""Approval agent (AD-6, AD-16). Drafts a decision via the ReasoningPort.
On any ReasoningError from the online adapter, falls back to the offline
adapter for that step and audit-logs the fallback (AD-15).
"""

from __future__ import annotations

import logging

from backend.core.domain import GraphState
from backend.core.errors import ReasoningError
from backend.core.ports import InventoryLedgerPort, ReasoningPort

logger = logging.getLogger(__name__)


def make_approval_node(reasoning: ReasoningPort, offline: ReasoningPort, ledger: InventoryLedgerPort):
    def approval(state: GraphState) -> dict:
        assert state.invoice is not None
        round_num = state.qa_revision_count + 1
        try:
            decision = reasoning.draft_approval(state.invoice, state.findings, round_num, state.critique_note)
        except ReasoningError as exc:
            logger.warning("approval: online reasoning failed (%s), falling back to offline", exc)
            ledger.append_audit_log(
                state.invoice.invoice_number,
                "reasoning_fallback",
                f"Online reasoning failed at Approval round {round_num}: {exc}",
            )
            decision = offline.draft_approval(state.invoice, state.findings, round_num, state.critique_note)
        decision.round = round_num
        logger.info("approval: round=%d draft=%s", round_num, decision.decision)
        return {"approval_decision": decision, "stage": "qa_critic"}

    return approval
