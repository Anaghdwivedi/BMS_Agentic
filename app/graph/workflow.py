"""
Evaluation Workflow — Phase 14
===============================
Location: app/graph/workflow.py

Defines the LangGraph StateGraph, nodes, and conditional edges.
"""
from langgraph.graph import StateGraph, START, END
from langgraph_checkpoint_sqlite import SqliteSaver
from app.graph.state import BidEvaluationState
from app.graph.nodes import (
    technical_scoring_node,
    financial_evaluation_node,
    decision_engine_node,
    consistency_reflection_node,
    final_reporting_node
)
from app.core.logger import get_logger

logger = get_logger(__name__)

def should_proceed_to_finance(state: BidEvaluationState):
    """
    Conditional edge: Should we even evaluate the price?
    If quality score is < 40, we stop early.
    """
    score = state.get("quality_score", 0)
    if score < 40:
        logger.warning(f"[Graph] Quality score {score} below threshold. Skipping Financial.")
        return "reject_path"
    return "continue_path"

def create_evaluation_graph():
    """Builds the StateGraph for Phase 14."""
    
    workflow = StateGraph(BidEvaluationState)

    # 1. Add Nodes
    workflow.add_node("technical_scoring", technical_scoring_node)
    workflow.add_node("financial_evaluation", financial_evaluation_node)
    workflow.add_node("decision_engine", decision_engine_node)
    workflow.add_node("consistency_reflection", consistency_reflection_node)
    workflow.add_node("final_reporting", final_reporting_node)

    # 2. Define Edges
    workflow.add_edge(START, "technical_scoring")

    # Conditional logic after Technical Scoring
    workflow.add_conditional_edges(
        "technical_scoring",
        should_proceed_to_finance,
        {
            "continue_path": "financial_evaluation",
            "reject_path": "decision_engine" # Skip directly to decision (which will handle the reject)
        }
    )

    workflow.add_edge("financial_evaluation", "decision_engine")
    workflow.add_edge("decision_engine", "consistency_reflection")
    workflow.add_edge("consistency_reflection", "final_reporting")
    workflow.add_edge("final_reporting", END)

    # 3. Setup Persistence (Checkpointer)
    # This allow "time travel" and resuming if the process crashes.
    checkpointer = SqliteSaver.from_conn_string("data/graph_state.db")
    
    return workflow.compile(checkpointer=checkpointer)

# Singleton instance
evaluation_app = create_evaluation_graph()
