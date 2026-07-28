"""
Graph Nodes — Phase 14
======================
Location: app/graph/nodes.py

Stateless wrappers for existing Stage 9-13 workflows.
Each node takes a 'state' and returns updates to that state.
"""
from app.graph.state import BidEvaluationState
from app.workflows.stage_9_scoring import stage_9_scoring
from app.workflows.stage_10_financial import stage_10_financial
from app.workflows.stage_11_decision import stage_11_decision
from app.workflows.stage_12_reflection import stage_12_reflection
from app.workflows.stage_13_report import stage_13_report
from app.core.logger import get_logger

logger = get_logger(__name__)

def technical_scoring_node(state: BidEvaluationState) -> dict:
    """Node for Stage 9: Technical Evaluation."""
    logger.info(f"[Node] technical_scoring_node | Tender: {state['tender_id']}")
    result = stage_9_scoring({"tender_id": state["tender_id"]})
    return {
        "stage_9_output": result,
        "quality_score": result.get("quality_score", 0.0),
        "messages": [f"Technical evaluation completed with score {result.get('quality_score')}"]
    }

def financial_evaluation_node(state: BidEvaluationState) -> dict:
    """Node for Stage 10: Financial Evaluation."""
    logger.info(f"[Node] financial_evaluation_node | Tender: {state['tender_id']}")
    # Stage 10 requires tender_id
    result = stage_10_financial({"tender_id": state["tender_id"]})
    return {
        "stage_10_output": result,
        "financial_score": result.get("financial_score", 0.0),
        "messages": [f"Financial evaluation completed with score {result.get('financial_score')}"]
    }

def decision_engine_node(state: BidEvaluationState) -> dict:
    """Node for Stage 11: Final Decision."""
    logger.info(f"[Node] decision_engine_node | Tender: {state['tender_id']}")
    result = stage_11_decision({"tender_id": state["tender_id"]})
    return {
        "stage_11_output": result,
        "final_qcbs_score": result.get("final_qcbs_score", 0.0),
        "award_decision": result.get("award_decision", "UNKNOWN"),
        "messages": [f"Decision engine produced: {result.get('award_decision')}"]
    }

def consistency_reflection_node(state: BidEvaluationState) -> dict:
    """Node for Stage 12: Internal Audit / Reflection."""
    logger.info(f"[Node] consistency_reflection_node | Tender: {state['tender_id']}")
    result = stage_12_reflection({"tender_id": state["tender_id"]})
    return {
        "stage_12_output": result,
        "is_clean": result.get("is_clean", False),
        "critical_count": result.get("critical_count", 0),
        "warning_count": result.get("warning_count", 0),
        "messages": [f"Reflection complete. Found {result.get('critical_count')} critical issues."]
    }

def final_reporting_node(state: BidEvaluationState) -> dict:
    """Node for Stage 13: Reporting."""
    logger.info(f"[Node] final_reporting_node | Tender: {state['tender_id']}")
    result = stage_13_report({"tender_id": state["tender_id"]})
    return {
        "stage_13_output": result,
        "messages": ["Final report generated successfully."]
    }
