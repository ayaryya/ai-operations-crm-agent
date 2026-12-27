from typing import Literal
from pydantic import BaseModel, Field


class CalendarSyncResultRequest(BaseModel):
    event_id: str
    status: Literal[
        "synced",
        "failed",
    ]
    google_event_id: str | None = None
    error: str | None = None
    google_calendar_id: str | None = None
    sync_attempt: int = Field(ge=1)


class EmailSendResultRequest(BaseModel):
    event_id: str
    status: Literal[
        "sent",
        "failed",
    ]
    external_message_id: str | None = None
    error: str | None = None


class PrepareFollowUpRequest(BaseModel):
    subject: str
    body: str


class EmailClaimRequest(BaseModel):
    event_id: str = Field(min_length=1, max_length=160)


class CalendarClaimRequest(BaseModel):
    event_id: str = Field(min_length=1, max_length=160)
    sync_attempt: int = Field(ge=1)
