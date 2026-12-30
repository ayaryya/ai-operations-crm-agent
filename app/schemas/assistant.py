from typing import Any
from pydantic import BaseModel, Field, field_validator
from app.agent.memory import CHANGE_LABELS, ConversationTurn


class ConfirmedAction(BaseModel):
    """A change the assistant proposed and the user accepted. Permissions are checked again when it runs."""

    token: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    tool_name: str
    arguments: dict[str, Any]

    @field_validator("tool_name")
    @classmethod
    def only_changes(
        cls,
        value: str,
    ) -> str:
        if value not in CHANGE_LABELS:
            raise ValueError("Not an action that can be confirmed.")
        return value


class AssistantRequest(BaseModel):
    message: str = Field(
        min_length=1,
        max_length=2000,
    )
    history: list[ConversationTurn] = Field(
        default_factory=list,
        max_length=20,
    )
    confirm: ConfirmedAction | None = None


class AssistantResponse(BaseModel):
    answer: str
    decision: dict[str, Any] | None
    tool_result: dict[str, Any] | None
    error: dict[str, Any] | None
    resolved_message: str | None = None
    confirmation: dict[str, Any] | None = None
    references: str | None = None
