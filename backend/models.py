from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

class SessionCreate(BaseModel):
    topic: str
    special_instructions: Optional[str] = None

class SourceResponse(BaseModel):
    id: int
    title: str
    url: str
    snippet: str
    status: str

class SourceApprove(BaseModel):
    approved_source_ids: List[int]
    rejected_source_ids: List[int]
    special_instructions: Optional[str] = None

class SessionStatus(BaseModel):
    id: int
    topic: str
    status: str
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    special_instructions: Optional[str] = None
    final_report: Optional[str] = None
