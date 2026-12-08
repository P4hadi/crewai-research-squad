from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

class SessionCreate(BaseModel):
    topic: str

class SourceResponse(BaseModel):
    id: int
    title: str
    url: str
    snippet: str
    status: str

class SourceApprove(BaseModel):
    approved_source_ids: List[int]
    rejected_source_ids: List[int]

class SessionStatus(BaseModel):
    id: int
    topic: str
    status: str
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
