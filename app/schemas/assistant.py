from typing import Any
from pydantic import BaseModel, Field


class AssistantRequest(BaseModel):
    message: str = Field(
        min_length=1,
        max_length=2000,
    )


class AssistantResponse(BaseModel):
    answer: str
    decision: dict[str, Any] | None
    tool_result: dict[str, Any] | None
    error: dict[str, Any] | None
