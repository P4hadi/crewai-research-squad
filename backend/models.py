from pydantic import BaseModel
from typing import Optional, List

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
