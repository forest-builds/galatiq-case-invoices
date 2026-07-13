"""LangGraph StateGraph wiring (AD-1, AD-14). The application service
inside the hexagonal core -- orchestrates the 5 agents through Ports,
never touches I/O directly.
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph
from langgraph.graph.state import CompiledStateGraph

from backend.core.agents.approval import make_approval_node
from backend.core.agents.ingestion import make_ingestion_node
from backend.core.agents.payment import make_finalize_node
from backend.core.agents.qa_critic import make_qa_node
from backend.core.agents.validation import make_validation_node
from backend.core.domain import GraphState
from backend.core.ports import InventoryLedgerPort, InvoiceSourcePort, PaymentPort, ReasoningPort


def build_graph(
    source_port: InvoiceSourcePort,
    ledger_port: InventoryLedgerPort,
    reasoning_port: ReasoningPort,
    offline_port: ReasoningPort,
    payment_port: PaymentPort,
) -> CompiledStateGraph:
    graph = StateGraph(GraphState)

    graph.add_node("ingestion", make_ingestion_node(source_port, reasoning_port, offline_port))
    graph.add_node("validation", make_validation_node(ledger_port))
    graph.add_node("approval", make_approval_node(reasoning_port, offline_port, ledger_port))
    graph.add_node("qa_critic", make_qa_node(reasoning_port, offline_port, ledger_port))
    graph.add_node("finalize", make_finalize_node(ledger_port, payment_port))

    graph.set_entry_point("ingestion")
    graph.add_edge("ingestion", "validation")

    graph.add_conditional_edges(
        "validation",
        lambda s: s.stage,
        {"ingestion": "ingestion", "approval": "approval"},
    )

    graph.add_edge("approval", "qa_critic")

    graph.add_conditional_edges(
        "qa_critic",
        lambda s: s.stage,
        {"approval": "approval", "payment": "finalize", "rejected": "finalize", "escalated": "finalize"},
    )

    graph.add_edge("finalize", END)

    return graph.compile()


def run_invoice(
    source_path: str,
    source_port: InvoiceSourcePort,
    ledger_port: InventoryLedgerPort,
    reasoning_port: ReasoningPort,
    offline_port: ReasoningPort,
    payment_port: PaymentPort,
) -> GraphState:
    """Run the full pipeline for one invoice file and return the final
    state as a GraphState (LangGraph's .invoke() returns a plain dict --
    this re-wraps it for typed downstream consumption, e.g. by the CLI)."""
    compiled = build_graph(source_port, ledger_port, reasoning_port, offline_port, payment_port)
    result = compiled.invoke(GraphState(source_path=source_path), {"recursion_limit": 50})
    return GraphState(**result)
