"""Online reasoning adapter backed by xAI's Grok via langchain-xai (AD-5).

Reads XAI_API_KEY (required -- if this class is instantiated without it set,
that's a caller error and is allowed to raise KeyError directly, not
something this module handles gracefully) and XAI_MODEL (default "grok-4")
from the environment.

AD-15: every outbound call is wrapped in try/except. ANY exception --
auth failure, network error, timeout, malformed/unparseable structured
output -- is caught here and re-raised as core.errors.ReasoningError (or
ReasoningTimeoutError for actual timeouts). Nothing from langchain_xai,
langchain_openai, openai, or pydantic validation is ever allowed to escape
this module; graph.py depends on catching exactly core.errors.ReasoningError
at the node boundary and falling back to the offline adapter.
"""

from __future__ import annotations

import os

import openai
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_xai import ChatXAI
from pydantic import BaseModel

from backend.core.domain import ApprovalDecision, CritiqueNote, Finding, Invoice
from backend.core.errors import ReasoningError, ReasoningTimeoutError
from backend.core.ports import QAVerdict, ReasoningPort


class _FieldVerification(BaseModel):
    """Internal to this module -- not a shared domain entity. Structured
    response shape for verify_field's targeted LLM call."""

    resolved_value: str | None

_DEFAULT_MODEL = "grok-4"

# The SAME decision policy the offline adapter applies as pure rules (see
# adapters/reasoning/offline.py). Given to the model as hard instructions --
# it may exercise judgment on rationale quality and on genuinely ambiguous
# phrasing, but must never produce a decision that contradicts this policy.
_POLICY_TEXT = """
Apply this decision policy exactly -- it encodes a business rule, not a judgment call:

1. If ANY finding has category FRAUD_SIGNAL, CURRENCY_MISMATCH, or DUPLICATE_INVOICE,
   the decision MUST be "escalate_to_human" (these require human/investigative
   judgment and must never be auto-decided).
2. Else, if ANY finding has severity CRITICAL, the decision MUST be "reject".
3. Else, if the invoice total amount is greater than $10,000 AND any finding has
   severity WARNING, the decision MUST be "escalate_to_human" (invoices over $10,000
   require additional scrutiny).
4. Else, the decision MUST be "approve".

Tightness ordering, loosest to tightest: approve < escalate_to_human < reject.

You must never contradict this policy -- for example, you must never approve an
invoice when a CRITICAL finding is present. You may exercise judgment on the
quality and clarity of the rationale text and on how to phrase genuinely
ambiguous cases, but the decision itself must always be the one this policy,
deterministically applied to the given findings, requires.
"""


def _format_findings(findings: list[Finding]) -> str:
    if not findings:
        return "(no findings)"
    return "\n".join(
        f"- category={f.category} severity={f.severity} message={f.message!r}"
        for f in findings
    )


def _format_invoice(invoice: Invoice) -> str:
    return (
        f"invoice_number={invoice.invoice_number}\n"
        f"vendor={invoice.vendor_parsed or invoice.vendor_raw}\n"
        f"amount={invoice.amount}\n"
        f"due_date={invoice.due_date_parsed or invoice.due_date_raw}\n"
        f"line_items={[li.matched_item or li.raw_name for li in invoice.line_items]}"
    )


class GrokReasoningAdapter(ReasoningPort):
    """Online ReasoningPort implementation using xAI's Grok (langchain-xai)."""

    def __init__(self) -> None:
        api_key = os.environ["XAI_API_KEY"]
        model = os.environ.get("XAI_MODEL", _DEFAULT_MODEL)
        self._llm = ChatXAI(model=model, api_key=api_key, temperature=0)

    def draft_approval(
        self,
        invoice: Invoice,
        findings: list[Finding],
        round: int,
        critique_note: CritiqueNote | None,
    ) -> ApprovalDecision:
        system = (
            "You are the Approval agent in an invoice-processing pipeline. You "
            "draft an approval decision for an invoice given a list of "
            "deterministic validation findings.\n" + _POLICY_TEXT
        )
        human_parts = [
            f"Invoice:\n{_format_invoice(invoice)}",
            f"Findings:\n{_format_findings(findings)}",
            f"This is round {round}.",
        ]
        if critique_note is not None:
            human_parts.append(
                "This is a revision round. QA/Critic reviewed a prior draft and "
                "required the following change -- your rationale MUST explicitly "
                f"reference it: {critique_note.required_change!r}. Targeted "
                f"findings from QA:\n{_format_findings(critique_note.targeted_findings)}"
            )
        human_parts.append(
            "Produce a decision (approve/reject/escalate_to_human) and a "
            "rationale that explicitly names which findings (by category and "
            "message) drove the decision."
        )
        human = "\n\n".join(human_parts)

        try:
            structured = self._llm.with_structured_output(ApprovalDecision)
            result = structured.invoke(
                [SystemMessage(content=system), HumanMessage(content=human)]
            )
            if not isinstance(result, ApprovalDecision):
                raise ReasoningError(
                    f"Grok draft_approval returned unexpected type: {type(result)!r}"
                )
            if result.round != round:
                # `round` is authoritative from the graph, not the model's
                # own (possibly hallucinated) claim about which round it is.
                result = result.model_copy(update={"round": round})
            return result
        except ReasoningError:
            raise
        except openai.APITimeoutError as exc:
            raise ReasoningTimeoutError(
                f"Grok draft_approval timed out: {exc}"
            ) from exc
        except Exception as exc:  # noqa: BLE001 -- AD-15: nothing may escape this module
            raise ReasoningError(f"Grok draft_approval failed: {exc}") from exc

    def critique(
        self, invoice: Invoice, findings: list[Finding], draft: ApprovalDecision
    ) -> QAVerdict:
        system = (
            "You are the QA/Critic agent in an invoice-processing pipeline. You "
            "adversarially review the Approval agent's draft decision against "
            "the findings and the decision policy below. Your authority is "
            "tighten-only: you may 'concur' with the draft (decision = the "
            "draft's decision), 'tighten' it to a strictly stricter decision "
            "(decision = the corrected decision), or 'revise' by bouncing it "
            "back to Approval with a critique_note (targeted_findings + "
            "required_change) describing what Approval must fix. You must "
            "never move a decision to something looser than the draft.\n"
            + _POLICY_TEXT
        )
        human = (
            f"Invoice:\n{_format_invoice(invoice)}\n\n"
            f"Findings:\n{_format_findings(findings)}\n\n"
            f"Approval's draft decision: {draft.decision}\n"
            f"Approval's draft rationale: {draft.rationale}\n\n"
            "Review the draft against the findings and the policy above. "
            "Respond with a QAVerdict: action='concur' if the draft's decision "
            "is already correct or already at least as tight as the policy "
            "requires; action='tighten' if the policy clearly requires "
            "something strictly stricter than the draft (set decision to the "
            "corrected, tighter decision); or action='revise' if the draft's "
            "rationale or reasoning is inadequate in a way Approval should "
            "redo, without you determining the exact correct decision "
            "yourself (set critique_note instead of decision in that case)."
        )

        try:
            structured = self._llm.with_structured_output(QAVerdict)
            result = structured.invoke(
                [SystemMessage(content=system), HumanMessage(content=human)]
            )
            if not isinstance(result, QAVerdict):
                raise ReasoningError(
                    f"Grok critique returned unexpected type: {type(result)!r}"
                )
            return result
        except ReasoningError:
            raise
        except openai.APITimeoutError as exc:
            raise ReasoningTimeoutError(f"Grok critique timed out: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 -- AD-15: nothing may escape this module
            raise ReasoningError(f"Grok critique failed: {exc}") from exc

    def verify_field(self, field_name: str, raw_value: str, context: dict) -> str | None:
        system = (
            "You are Ingestion's field-verification step in an invoice-processing "
            "pipeline. A deterministic parser could not resolve a specific field on "
            "the first pass; you get one targeted attempt to interpret the raw text "
            "it extracted. You are NOT extracting from the original document -- you "
            "only see what the parser already pulled out, plus surrounding context.\n\n"
            "Return resolved_value=null if the raw text is genuinely unresolvable "
            "(e.g. a relative reference like 'yesterday' with no anchor date, or "
            "text that isn't actually the field it claims to be). Never fabricate a "
            "plausible-looking value you cannot actually justify from the raw text."
        )
        human = (
            f"Field: {field_name}\n"
            f"Raw extracted value: {raw_value!r}\n"
            f"Other context from the same invoice: {context!r}\n\n"
            f"What is the correct, clean value for {field_name!r}? "
            "For a date field, respond in ISO format (YYYY-MM-DD) if resolvable."
        )

        try:
            structured = self._llm.with_structured_output(_FieldVerification)
            result = structured.invoke(
                [SystemMessage(content=system), HumanMessage(content=human)]
            )
            if not isinstance(result, _FieldVerification):
                raise ReasoningError(
                    f"Grok verify_field returned unexpected type: {type(result)!r}"
                )
            return result.resolved_value
        except ReasoningError:
            raise
        except openai.APITimeoutError as exc:
            raise ReasoningTimeoutError(f"Grok verify_field timed out: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 -- AD-15: nothing may escape this module
            raise ReasoningError(f"Grok verify_field failed: {exc}") from exc
