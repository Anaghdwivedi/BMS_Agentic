"""
Graph State Definition — Phase 14
=================================
Location: app/graph/state.py

Defines the TypedDict schema that LangGraph uses to pass state between nodes.
"""
from typing import TypedDict, List, Optional, Annotated
import operator

class BidEvaluationState(TypedDict):
    """
    The state object for the evaluation subgraph (Stages 9-13).
    """
    tender_id: str
    
    # Core outputs gathered from stages
    stage_9_output: Optional[dict]
    stage_10_output: Optional[dict]
    stage_11_output: Optional[dict]
    stage_12_output: Optional[dict]
    stage_13_output: Optional[dict]
    
    # Control flags
    eligibility_status: str
    quality_score: float
    financial_score: float
    final_qcbs_score: float
    award_decision: str
    
    # Audit & Error Handling
    is_clean: bool
    critical_count: int
    warning_count: int
    
    # Messages / Logs (using Annotated to specify how updates are merged)
    messages: Annotated[List[str], operator.add]
    errors: Annotated[List[str], operator.add]

    # Meta
    next_node: Optional[str]
