from pydantic import BaseModel, ConfigDict
from typing import Optional, List, Dict, Any
from datetime import datetime

class SessionCreate(BaseModel):
    topic: str
    special_instructions: Optional[str] = None

class SourceResponse(BaseModel):
    authority_tier: str
    link_status: Optional[str] = None
    citation_metadata: Optional[Dict[str, Any]] = None
    publication_year: Optional[str] = None
    target_sources: int
    min_sources: int = 5
    max_sources: int = 10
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
    model_config = ConfigDict(from_attributes=True)

    id: int
    topic: str
    status: str
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    special_instructions: Optional[str] = None
    final_report: Optional[str] = None
    claim_verification: Optional[Dict[str, Any]] = None
    integrity_metrics: Optional[Dict[str, Any]] = None
