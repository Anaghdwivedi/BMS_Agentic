from pydantic import BaseModel, Field
from datetime import datetime
from typing import Dict, Any, Optional
from enum import Enum

class HITLStatus(str, Enum):
    WAITING       = "WAITING_FOR_HUMAN"
    APPROVED      = "APPROVED"
    REJECTED      = "REJECTED"
    AUTO_APPROVED = "AUTO_APPROVED"
    FAILED        = "FAILED"

class HITLTaskType(str, Enum):
    EMAIL_APPROVAL   = "EMAIL_APPROVAL"
    QUERY_APPROVAL   = "QUERY_APPROVAL"
    GENERAL_REVIEW   = "GENERAL_REVIEW"

class HITLTask(BaseModel):
    task_id: str
    type: HITLTaskType
    tender_id: Optional[str] = None
    data: Dict[str, Any]
    status: HITLStatus = HITLStatus.WAITING
    created_at: datetime = Field(default_factory=datetime.now)
    expires_at: datetime
    message: Optional[str] = None

    class Config:
        use_enum_values = True
