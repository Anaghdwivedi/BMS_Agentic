"""
Response Models — Phase 2
==========================
Location: app/models/response_models.py

Pydantic models for QueryAgent output and GapAnalyzer results.
"""
from pydantic import BaseModel, Field
from typing import List, Optional

class GapItem(BaseModel):
    """Represents a single gap identified between company and tender."""
    gap_type:        str = Field(..., description="Type of gap (e.g., turnover_gap, experience_gap)")
    tender_requires: str = Field(..., description="Min requirement specified in tender")
    company_has:     str = Field(..., description="What company currently possesses")
    severity:        str = Field(..., description="Risk level: HIGH, MEDIUM, LOW")
    description:     Optional[str] = ""

class QueryItem(BaseModel):
    """A specifically targeted query for the tender authority."""
    question:      str = Field(..., description="The clarification question text")
    category:      str = Field(..., description="Eligibility / Technical / Financial / Document")
    gap_addressed: str = Field(..., description="The gap_type this query targets")
    priority:      str = Field(..., description="MUST_ASK, GOOD_TO_ASK, OPTIONAL")

class QueryAgentOutput(BaseModel):
    """Final output from Step 2: Query Agent."""
    tender_id:         str
    company_name:      str
    risk_level:        str = "LOW"
    gaps_identified:   List[GapItem] = []
    queries_generated: List[QueryItem] = []
    total_queries:     int = 0
    message:           Optional[str] = ""


# ── API response envelopes ────────────────────────────────────────────────────

from typing import Dict, Any


class PipelineResponse(BaseModel):
    status:    str
    tender_id: Optional[str] = None
    results:   Optional[Dict[str, Any]] = None
    message:   Optional[str] = None


class HealthResponse(BaseModel):
    status:   str
    app:      str
    version:  str
    services: Dict[str, Any] = {}
    message:  Optional[str] = None
