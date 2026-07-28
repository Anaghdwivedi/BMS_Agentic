"""
Request Models
==============
Location: app/models/request_models.py

Pydantic models for validating all incoming API request bodies.
"""
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any


class PipelineRequest(BaseModel):
    tender: str = Field(..., min_length=10, description="Raw tender text to process")
    vendor_id: Optional[str] = None
    eval_method: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class DocumentRequest(BaseModel):
    tender: str = Field(..., min_length=10, description="Tender text to extract")


class HITLActionRequest(BaseModel):
    comment: Optional[str] = Field(default="", max_length=2000)


class ResumeRequest(BaseModel):
    tender_id: str = Field(..., min_length=1, description="Tender ID to resume")
    start_at: int  = Field(default=1, ge=1, le=13, description="Stage number to resume from")
    eval_method: Optional[str] = Field(default="QCBS", description="Evaluation method (QCBS or L1)")
    metadata: Optional[Dict[str, Any]] = None
