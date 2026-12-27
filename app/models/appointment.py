import enum
from datetime import datetime
from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    Text,
    func,
    String,
    CheckConstraint,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import (
    Mapped,
    mapped_column,
)
from app.database import Base
from sqlalchemy.dialects.postgresql import ExcludeConstraint


class CalendarSyncStatus(str, enum.Enum):
    NOT_SYNCED = "not_synced"
    PENDING = "pending"
    SYNCED = "synced"
    FAILED = "failed"


class AppointmentStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    NO_SHOW = "no_show"


class AppointmentModel(Base):
    __tablename__ = "appointments"

    __table_args__ = (
        CheckConstraint(
            "scheduled_end > scheduled_start",
            name="ck_appointment_valid_time",
        ),
        Index(
            "ix_appointment_employee_schedule",
            "employee_id",
            "scheduled_start",
            "scheduled_end",
        ),
        UniqueConstraint(
            "google_calendar_id",
            "google_event_id",
            name="uq_appointment_google_event",
        ),
        ExcludeConstraint(
            ("employee_id", "="),
            (
                text("tstzrange(scheduled_start, scheduled_end, '[)')"),
                "&&",
            ),
            where=text("status = 'SCHEDULED'"),
            using="gist",
            name="ex_appointment_employee_overlap",
        ),
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    cancelled_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"),
        nullable=True,
    )
    cancellation_reason: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    google_calendar_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    calendar_sync_attempts: Mapped[int] = mapped_column(
        default=0,
        nullable=False,
    )
    calendar_last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
    )
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id"),
        nullable=False,
        index=True,
    )
    employee_id: Mapped[int] = mapped_column(
        ForeignKey("employees.id"),
        nullable=False,
        index=True,
    )
    scheduled_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    scheduled_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    status: Mapped[AppointmentStatus] = mapped_column(
        Enum(
            AppointmentStatus,
            name="appointment_status",
        ),
        default=AppointmentStatus.SCHEDULED,
        nullable=False,
    )
    created_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    google_event_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        index=True,
    )
    calendar_sync_status: Mapped[CalendarSyncStatus] = mapped_column(
        Enum(
            CalendarSyncStatus,
            name="calendar_sync_status",
        ),
        default=CalendarSyncStatus.NOT_SYNCED,
        nullable=False,
    )
    calendar_sync_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )
    calendar_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    calendar_sync_version: Mapped[int] = mapped_column(
        default=1,
        server_default="1",
        nullable=False,
    )
    calendar_sync_operation: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )
    calendar_sync_version_attempts: Mapped[int] = mapped_column(
        default=0,
        server_default="0",
        nullable=False,
    )

    automation_archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    automation_archive_reason: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    calendar_delivery_claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
