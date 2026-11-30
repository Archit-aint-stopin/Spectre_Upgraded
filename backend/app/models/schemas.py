
from typing import Optional

from pydantic import BaseModel, Field


class Message(BaseModel):
    text: str = Field(max_length=10000)
    language: str = "mixed"
    current_task: Optional[str] = None
    step_index: int = Field(default=0, ge=0)
    session_id: Optional[str] = None


class SessionResponse(BaseModel):
    session_id: str
    language: str
    active_task: Optional[str] = None
    step_index: int = 0
