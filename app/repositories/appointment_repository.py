from datetime import datetime, timezone
from sqlalchemy.orm import Session
from app.models.appointment import (
    AppointmentModel,
    AppointmentStatus,
    CalendarSyncStatus,
)
from datetime import timedelta
from sqlalchemy import select, and_, or_, update
from app.services.calendar_retry_policy import (
    MAX_SYNC_ATTEMPTS,
    PENDING_TIMEOUT_MINUTES,
    get_retry_delay_minutes,
)
from sqlalchemy.exc import IntegrityError


class CalendarDispatchConflict(ValueError):
    pass


class AppointmentOverlapError(Exception):
    pass


class AppointmentRepository:
    def __init__(
        self,
        db: Session,
    ):
        self.db = db

    # بنشوف الموظف اللي في ال lead عنده ميعاد ف الوقت ده ولا لا
    def find_conflict(
        self,
        *,
        employee_id: int,
        scheduled_start: datetime,
        scheduled_end: datetime,
        exclude_appointment_id: int | None = None,
    ) -> AppointmentModel | None:
        statement = select(AppointmentModel).where(
            AppointmentModel.employee_id == employee_id,
            AppointmentModel.status == AppointmentStatus.SCHEDULED,
            AppointmentModel.scheduled_start < scheduled_end,
            AppointmentModel.scheduled_end > scheduled_start,
        )

        if exclude_appointment_id is not None:
            statement = statement.where(AppointmentModel.id != exclude_appointment_id)

        statement = statement.limit(1)
        return self.db.scalar(statement)

    def create(
        self,
        *,
        lead_id: int,
        employee_id: int,
        scheduled_start: datetime,
        scheduled_end: datetime,
        created_by_user_id: int,
        notes: str | None,
    ) -> AppointmentModel:
        appointment = AppointmentModel(
            lead_id=lead_id,
            employee_id=employee_id,
            scheduled_start=scheduled_start,
            scheduled_end=scheduled_end,
            status=AppointmentStatus.SCHEDULED,
            created_by_user_id=created_by_user_id,
            notes=notes,
            calendar_sync_version=1,
            calendar_sync_operation="create",
            calendar_sync_status=CalendarSyncStatus.PENDING,
            calendar_sync_version_attempts=0,
        )

        self.db.add(appointment)
        self.db.add(appointment)
        self._commit_appointment()
        self.db.refresh(appointment)

        return appointment

    def get_by_id(
        self,
        appointment_id: int,
    ) -> AppointmentModel | None:
        return self.db.get(
            AppointmentModel,
            appointment_id,
        )

    def mark_calendar_sync_started(
        self,
        *,
        appointment: AppointmentModel,
    ) -> AppointmentModel:
        statement = (
            update(AppointmentModel)
            .where(
                AppointmentModel.id == appointment.id,
                AppointmentModel.calendar_sync_version
                == appointment.calendar_sync_version,
                AppointmentModel.calendar_sync_operation
                == appointment.calendar_sync_operation,
                AppointmentModel.calendar_sync_version_attempts == 0,
                AppointmentModel.calendar_sync_status == CalendarSyncStatus.PENDING,
                AppointmentModel.automation_archived_at.is_(None),
            )
            .values(
                calendar_sync_status=CalendarSyncStatus.PENDING,
                calendar_sync_error=None,
                calendar_sync_attempts=AppointmentModel.calendar_sync_attempts + 1,
                calendar_sync_version_attempts=1,
                calendar_delivery_claimed_at=None,
                calendar_last_attempt_at=datetime.now(timezone.utc),
            )
            .execution_options(synchronize_session=False)
        )
        try:
            if self.db.execute(statement).rowcount != 1:
                raise CalendarDispatchConflict(
                    "Calendar dispatch already started or changed."
                )
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(appointment)
        return appointment

    def mark_calendar_synced(
        self,
        *,
        appointment: AppointmentModel,
        google_event_id: str | None = None,
        google_calendar_id: str | None = None,
    ) -> AppointmentModel:
        if google_event_id is not None:
            appointment.google_event_id = google_event_id

        if google_calendar_id is not None:
            appointment.google_calendar_id = google_calendar_id

        appointment.calendar_sync_status = CalendarSyncStatus.SYNCED
        appointment.calendar_sync_error = None
        appointment.calendar_synced_at = datetime.now(timezone.utc)

        self.db.commit()
        self.db.refresh(appointment)

        return appointment

    def mark_calendar_sync_failed(
        self,
        *,
        appointment: AppointmentModel,
        error_message: str,
    ) -> AppointmentModel:
        appointment.calendar_sync_status = CalendarSyncStatus.FAILED
        appointment.calendar_sync_error = error_message[:2000]
        self.db.commit()
        self.db.refresh(appointment)
        return appointment

    def mark_calendar_sync_pending(
        self,
        *,
        appointment: AppointmentModel,
    ) -> AppointmentModel:
        appointment.calendar_sync_status = CalendarSyncStatus.PENDING
        appointment.calendar_sync_error = None
        self.db.commit()
        self.db.refresh(appointment)
        return appointment

    def refresh(
        self,
        appointment: AppointmentModel,
    ) -> AppointmentModel:
        self.db.refresh(appointment)
        return appointment

    def update_schedule(
        self,
        *,
        appointment: AppointmentModel,
        scheduled_start: datetime,
        scheduled_end: datetime,
        notes: str | None = None,
    ) -> AppointmentModel:
        appointment.scheduled_start = scheduled_start
        appointment.scheduled_end = scheduled_end

        if notes is not None:
            appointment.notes = notes.strip() or None

        appointment.calendar_sync_version = AppointmentModel.calendar_sync_version + 1
        appointment.calendar_sync_operation = "update"
        appointment.calendar_delivery_claimed_at = None
        appointment.calendar_sync_version_attempts = 0
        appointment.calendar_sync_status = CalendarSyncStatus.PENDING
        appointment.calendar_sync_error = None

        self._commit_appointment()
        self.db.refresh(appointment)
        return appointment

    def cancel(
        self,
        *,
        appointment: AppointmentModel,
        cancelled_by_user_id: int,
        cancellation_reason: str | None = None,
    ) -> AppointmentModel:
        appointment.status = AppointmentStatus.CANCELLED
        appointment.cancelled_at = datetime.now(timezone.utc)
        appointment.cancelled_by_user_id = cancelled_by_user_id
        appointment.cancellation_reason = cancellation_reason

        appointment.calendar_sync_version = AppointmentModel.calendar_sync_version + 1
        appointment.calendar_sync_operation = "cancel"
        appointment.calendar_delivery_claimed_at = None
        appointment.calendar_sync_version_attempts = 0
        appointment.calendar_sync_status = CalendarSyncStatus.PENDING
        appointment.calendar_sync_error = None

        self.db.commit()
        self.db.refresh(appointment)

        return appointment

    def list_retry_candidates(
        self,
        *,
        now: datetime,
        limit: int = 100,
    ) -> list[AppointmentModel]:
        retry_conditions = []

        for attempts in range(MAX_SYNC_ATTEMPTS):
            retry_delay = get_retry_delay_minutes(attempts)
            failed_cutoff = now - timedelta(minutes=retry_delay)
            pending_cutoff = now - timedelta(
                minutes=max(
                    PENDING_TIMEOUT_MINUTES,
                    retry_delay,
                )
            )

            attempt_time = (
                AppointmentModel.updated_at
                if attempts == 0
                else AppointmentModel.calendar_last_attempt_at
            )

            retry_conditions.append(
                and_(
                    AppointmentModel.calendar_sync_version_attempts == attempts,
                    or_(
                        and_(
                            AppointmentModel.calendar_sync_status
                            == CalendarSyncStatus.FAILED,
                            attempt_time <= failed_cutoff,
                        ),
                        and_(
                            AppointmentModel.calendar_sync_status
                            == CalendarSyncStatus.PENDING,
                            attempt_time <= pending_cutoff,
                        ),
                    ),
                )
            )

        stmt = (
            select(AppointmentModel)
            .where(
                AppointmentModel.calendar_sync_operation.in_(
                    ["create", "update", "cancel"]
                ),
                AppointmentModel.automation_archived_at.is_(None),
                AppointmentModel.calendar_sync_version_attempts < MAX_SYNC_ATTEMPTS,
                or_(*retry_conditions),
            )
            .order_by(
                AppointmentModel.updated_at.asc(),
                AppointmentModel.id.asc(),
            )
            .limit(limit)
        )

        return list(self.db.scalars(stmt).all())

    def _commit_appointment(self) -> None:
        try:
            self.db.commit()

        except IntegrityError as exc:
            self.db.rollback()
            constraint_name = getattr(
                getattr(exc.orig, "diag", None),
                "constraint_name",
                None,
            )

            if constraint_name == "ex_appointment_employee_overlap":
                raise AppointmentOverlapError(
                    "Employee already has an appointment during this time."
                ) from exc

            raise

    def try_claim_calendar_retry(
        self,
        *,
        appointment_id: int,
        expected_version: int,
        expected_operation: str,
        expected_attempts: int,
    ) -> bool:
        if not 0 <= expected_attempts < MAX_SYNC_ATTEMPTS:
            return False

        now = datetime.now(timezone.utc)
        retry_delay = get_retry_delay_minutes(expected_attempts)

        failed_cutoff = now - timedelta(minutes=retry_delay)
        pending_cutoff = now - timedelta(
            minutes=max(
                PENDING_TIMEOUT_MINUTES,
                retry_delay,
            )
        )

        attempt_time = (
            AppointmentModel.updated_at
            if expected_attempts == 0
            else AppointmentModel.calendar_last_attempt_at
        )

        stmt = (
            update(AppointmentModel)
            .where(
                AppointmentModel.id == appointment_id,
                AppointmentModel.automation_archived_at.is_(None),
                AppointmentModel.calendar_sync_version == expected_version,
                AppointmentModel.calendar_sync_operation == expected_operation,
                AppointmentModel.calendar_sync_version_attempts == expected_attempts,
                or_(
                    and_(
                        AppointmentModel.calendar_sync_status
                        == CalendarSyncStatus.FAILED,
                        attempt_time <= failed_cutoff,
                    ),
                    and_(
                        AppointmentModel.calendar_sync_status
                        == CalendarSyncStatus.PENDING,
                        attempt_time <= pending_cutoff,
                    ),
                ),
            )
            .values(
                calendar_sync_status=CalendarSyncStatus.PENDING,
                calendar_delivery_claimed_at=None,
                calendar_sync_error=None,
                calendar_sync_attempts=(AppointmentModel.calendar_sync_attempts + 1),
                calendar_sync_version_attempts=(
                    AppointmentModel.calendar_sync_version_attempts + 1
                ),
                calendar_last_attempt_at=now,
                updated_at=now,
            )
            .returning(AppointmentModel.id)
            .execution_options(synchronize_session=False)
        )

        try:
            claimed_id = self.db.execute(stmt).scalar_one_or_none()
            self.db.commit()
            self.db.expire_all()

        except Exception:
            self.db.rollback()
            raise

        return claimed_id is not None

    def mark_calendar_sync_failed_if_current(
        self,
        *,
        appointment_id: int,
        expected_version: int,
        expected_operation: str,
        expected_attempts: int,
        error: str,
    ) -> bool:
        stmt = (
            update(AppointmentModel)
            .where(
                AppointmentModel.id == appointment_id,
                AppointmentModel.automation_archived_at.is_(None),
                AppointmentModel.calendar_sync_version == expected_version,
                AppointmentModel.calendar_sync_operation == expected_operation,
                AppointmentModel.calendar_sync_version_attempts == expected_attempts,
                AppointmentModel.calendar_sync_status == CalendarSyncStatus.PENDING,
            )
            .values(
                calendar_sync_status=CalendarSyncStatus.FAILED,
                calendar_sync_error=error[:500],
                updated_at=datetime.now(timezone.utc),
            )
            .returning(AppointmentModel.id)
            .execution_options(synchronize_session=False)
        )

        try:
            updated_id = self.db.execute(stmt).scalar_one_or_none()
            self.db.commit()
            self.db.expire_all()

        except Exception:
            self.db.rollback()
            raise

        return updated_id is not None

    def mark_exhausted_pending_as_failed(
        self,
        *,
        now: datetime,
    ) -> int:
        cutoff = now - timedelta(minutes=PENDING_TIMEOUT_MINUTES)
        stmt = (
            update(AppointmentModel)
            .where(
                AppointmentModel.calendar_sync_status == CalendarSyncStatus.PENDING,
                AppointmentModel.calendar_sync_version_attempts >= MAX_SYNC_ATTEMPTS,
                AppointmentModel.calendar_sync_operation.in_(
                    ["create", "update", "cancel"]
                ),
                AppointmentModel.automation_archived_at.is_(None),
                AppointmentModel.calendar_last_attempt_at <= cutoff,
            )
            .values(
                calendar_sync_status=CalendarSyncStatus.FAILED,
                calendar_sync_error=(
                    "Maximum sync attempts reached. Calendar callback timed out."
                ),
                updated_at=now,
            )
            .returning(AppointmentModel.id)
            .execution_options(synchronize_session=False)
        )

        try:
            updated_ids = self.db.execute(stmt).scalars().all()
            self.db.commit()
            self.db.expire_all()

        except Exception:
            self.db.rollback()
            raise

        return len(updated_ids)

    def get_by_id_for_update(
        self,
        appointment_id: int,
    ) -> AppointmentModel | None:
        stmt = (
            select(AppointmentModel)
            .where(AppointmentModel.id == appointment_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

        return self.db.scalar(stmt)

    def list_appointments(
        self,
        *,
        employee_id: int | None = None,
        lead_id: int | None = None,
        status: AppointmentStatus | None = None,
        start_from: datetime | None = None,
        end_before: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
        include_archived: bool = True,
    ) -> list[AppointmentModel]:
        stmt = select(AppointmentModel)
        if employee_id is not None:
            stmt = stmt.where(AppointmentModel.employee_id == employee_id)

        if not include_archived:
            stmt = stmt.where(AppointmentModel.automation_archived_at.is_(None))

        if lead_id is not None:
            stmt = stmt.where(AppointmentModel.lead_id == lead_id)

        if status is not None:
            stmt = stmt.where(AppointmentModel.status == status)

        if start_from is not None:
            stmt = stmt.where(AppointmentModel.scheduled_end > start_from)

        if end_before is not None:
            stmt = stmt.where(AppointmentModel.scheduled_start < end_before)

        stmt = (
            stmt.order_by(
                AppointmentModel.scheduled_start.asc(),
                AppointmentModel.id.asc(),
            )
            .offset(offset)
            .limit(limit)
        )

        return list(self.db.scalars(stmt).all())

    def update_status(
        self,
        *,
        appointment: AppointmentModel,
        status: AppointmentStatus,
    ) -> AppointmentModel:
        appointment.status = status
        self.db.commit()
        self.db.refresh(appointment)

        return appointment
