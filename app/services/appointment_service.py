from datetime import (
    datetime,
    timezone,
)
from app.models.lead import LeadStatus
from app.models.user import (
    UserModel,
    UserRole,
)
from app.repositories.appointment_repository import (
    AppointmentRepository,
)
from app.repositories.lead_repository import (
    LeadRepository,
)
from app.security.permissions import (
    Permission,
    has_permission,
)
from app.models.appointment import (
    AppointmentModel,
    AppointmentStatus,
    CalendarSyncStatus,
)
from app.repositories.appointment_repository import (
    AppointmentOverlapError,
)


class AppointmentValidationError(Exception):
    """Raised when appointment data is invalid."""


class AppointmentPermissionDeniedError(Exception):
    """Raised when the user cannot schedule an appointment."""


class AppointmentConflictError(Exception):
    """Raised when the employee already has an appointment."""


class AppointmentLeadNotFoundError(Exception):
    """Raised when the lead does not exist."""


class AppointmentNotFoundError(Exception):
    pass


class AppointmentService:
    def __init__(
        self,
        repository: AppointmentRepository,
        lead_repository: LeadRepository,
        current_user: UserModel,
    ):
        self.repository = repository
        self.lead_repository = lead_repository
        self.current_user = current_user

    def schedule_appointment(
        self,
        *,
        lead_id: int,
        scheduled_start: datetime,
        scheduled_end: datetime,
        notes: str | None = None,
    ):
        try:
            if not has_permission(
                self.current_user,
                Permission.APPOINTMENT_CREATE,
            ):
                raise AppointmentPermissionDeniedError(
                    "You do not have permission to create appointments."
                )

            if scheduled_start.tzinfo is None or scheduled_end.tzinfo is None:
                raise AppointmentValidationError(
                    "Appointment times must include a timezone."
                )

            if scheduled_end <= scheduled_start:
                raise AppointmentValidationError(
                    "Appointment end time must be after the start time."
                )

            now = datetime.now(timezone.utc)
            if scheduled_start <= now:
                raise AppointmentValidationError(
                    "Appointment must be scheduled in the future."
                )

            lead = self.lead_repository.get_by_id(lead_id)
            if lead is None:
                raise AppointmentLeadNotFoundError("Lead not found.")

            if lead.status != LeadStatus.QUALIFIED:
                raise AppointmentValidationError(
                    "Only qualified leads can have appointments."
                )

            if lead.assigned_employee_id is None:
                raise AppointmentValidationError(
                    "Lead must be assigned before scheduling an appointment."
                )

            employee_id = lead.assigned_employee_id
            if self.current_user.role == UserRole.SALES_AGENT:
                if self.current_user.employee_id != employee_id:
                    raise AppointmentPermissionDeniedError(
                        "You cannot schedule an appointment for a lead assigned to another sales agent."
                    )

            conflict = self.repository.find_conflict(
                employee_id=employee_id,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
            )
            if conflict is not None:
                raise AppointmentConflictError(
                    "The assigned sales agent already has an appointment during this time."
                )

            if notes is not None:
                notes = notes.strip() or None

            return self.repository.create(
                lead_id=lead.id,
                employee_id=employee_id,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                created_by_user_id=self.current_user.id,
                notes=notes,
            )
        except AppointmentOverlapError as exc:
            raise AppointmentConflictError(str(exc)) from exc

    def _can_manage_appointment(
        self,
        appointment,
    ) -> bool:
        if getattr(appointment, "automation_archived_at", None) is not None:
            return False
        if self.current_user.role in {
            UserRole.ADMIN,
            UserRole.SALES_MANAGER,
        }:
            return True

        if self.current_user.role == UserRole.SALES_AGENT:
            return self.current_user.employee_id == appointment.employee_id
        return False

    def can_change(
        self,
        appointment: AppointmentModel,
    ) -> bool:
        """Whether it can be moved or cancelled now: open, and not waiting for the calendar."""
        return (
            appointment.status == AppointmentStatus.SCHEDULED
            and appointment.calendar_sync_status == CalendarSyncStatus.SYNCED
            and bool(appointment.google_event_id)
            and has_permission(
                self.current_user,
                Permission.APPOINTMENT_UPDATE,
            )
            and self._can_manage_appointment(appointment)
        )

    def lead_name(
        self,
        appointment: AppointmentModel,
    ) -> str | None:
        """The client's name, only when this user may open the lead itself."""
        lead = self.lead_repository.get_by_id(appointment.lead_id)
        user = self.current_user
        allowed = lead is not None and (
            user.role
            in {
                UserRole.ADMIN,
                UserRole.SALES_MANAGER,
            }
            or lead.created_by_user_id == user.id
            or (
                user.employee_id is not None
                and lead.assigned_employee_id == user.employee_id
            )
        )
        return lead.full_name if allowed else None

    def update_appointment(
        self,
        *,
        appointment_id: int,
        scheduled_start: datetime,
        scheduled_end: datetime,
        notes: str | None = None,
    ):
        try:
            if not has_permission(
                self.current_user,
                Permission.APPOINTMENT_UPDATE,
            ):
                raise AppointmentPermissionDeniedError(
                    "You do not have permission to update appointments."
                )

            appointment = self.repository.get_by_id_for_update(appointment_id)
            if appointment is None:
                raise AppointmentNotFoundError("Appointment not found.")

            if not self._can_manage_appointment(appointment):
                raise AppointmentPermissionDeniedError(
                    "You cannot update this appointment."
                )

            if appointment.status != AppointmentStatus.SCHEDULED:
                raise AppointmentValidationError(
                    "Only scheduled appointments can be updated."
                )

            if scheduled_start.utcoffset() is None or scheduled_end.utcoffset() is None:
                raise AppointmentValidationError(
                    "Appointment times must include a timezone."
                )

            self._ensure_calendar_sync_ready(appointment)
            # Normalize timestamps to UTC
            scheduled_start = scheduled_start.astimezone(timezone.utc)
            scheduled_end = scheduled_end.astimezone(timezone.utc)
            if scheduled_end <= scheduled_start:
                raise AppointmentValidationError(
                    "Appointment end time must be after the start time."
                )

            # Reject appointments in the past
            if scheduled_start <= datetime.now(timezone.utc):
                raise AppointmentValidationError(
                    "Appointment must be scheduled in the future."
                )

            conflict = self.repository.find_conflict(
                employee_id=appointment.employee_id,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                exclude_appointment_id=appointment.id,
            )
            if conflict is not None:
                raise AppointmentConflictError(
                    "The assigned sales agent already has an appointment during this time."
                )

            return self.repository.update_schedule(
                appointment=appointment,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                notes=notes,
            )
        except AppointmentOverlapError as exc:
            raise AppointmentConflictError(str(exc)) from exc

    def cancel_appointment(
        self,
        *,
        appointment_id: int,
        cancellation_reason: str | None = None,
    ):
        if not has_permission(
            self.current_user,
            Permission.APPOINTMENT_UPDATE,
        ):
            raise AppointmentPermissionDeniedError(
                "You do not have permission to cancel appointments."
            )

        appointment = self.repository.get_by_id_for_update(appointment_id)
        if appointment is None:
            raise AppointmentNotFoundError("Appointment not found.")

        if not self._can_manage_appointment(appointment):
            raise AppointmentPermissionDeniedError(
                "You cannot cancel this appointment."
            )

        if appointment.status == AppointmentStatus.CANCELLED:
            return appointment

        if appointment.status != AppointmentStatus.SCHEDULED:
            raise AppointmentValidationError(
                "Only scheduled appointments can be cancelled."
            )

        self._ensure_calendar_sync_ready(appointment)
        return self.repository.cancel(
            appointment=appointment,
            cancelled_by_user_id=self.current_user.id,
            cancellation_reason=cancellation_reason,
        )

    def _ensure_calendar_sync_ready(
        self,
        appointment: AppointmentModel,
    ) -> None:
        if appointment.calendar_sync_status != CalendarSyncStatus.SYNCED:
            raise AppointmentConflictError(
                "Previous calendar synchronization must be completed before starting a new operation."
            )

        if not appointment.google_event_id:
            raise AppointmentConflictError("Google Calendar event ID is missing.")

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

        if not has_permission(
            self.current_user,
            Permission.APPOINTMENT_READ,
        ):
            raise AppointmentPermissionDeniedError(
                "You do not have permission to view appointments."
            )

        if self.current_user.role == UserRole.SALES_AGENT:
            own_employee_id = self.current_user.employee_id

            if own_employee_id is None:
                raise AppointmentPermissionDeniedError(
                    "User is not linked to an employee."
                )

            if employee_id is not None and employee_id != own_employee_id:
                raise AppointmentPermissionDeniedError(
                    "You can only view your own appointments."
                )

            employee_id = own_employee_id

        elif self.current_user.role not in {
            UserRole.ADMIN,
            UserRole.SALES_MANAGER,
        }:
            raise AppointmentPermissionDeniedError("Appointment access is not allowed.")

        if not 1 <= limit <= 100:
            raise AppointmentValidationError("Limit must be between 1 and 100.")

        if offset < 0:
            raise AppointmentValidationError("Offset cannot be negative.")

        for value in (start_from, end_before):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() is None
            ):
                raise AppointmentValidationError(
                    "Datetime must include timezone information."
                )

        if start_from is not None:
            start_from = start_from.astimezone(timezone.utc)

        if end_before is not None:
            end_before = end_before.astimezone(timezone.utc)

        if (
            start_from is not None
            and end_before is not None
            and start_from >= end_before
        ):
            raise AppointmentValidationError("Invalid appointment time range.")

        return self.repository.list_appointments(
            employee_id=employee_id,
            lead_id=lead_id,
            status=status,
            start_from=start_from,
            end_before=end_before,
            limit=limit,
            offset=offset,
            include_archived=include_archived,
        )

    def check_employee_availability(
        self,
        *,
        employee_id: int,
        scheduled_start: datetime,
        scheduled_end: datetime,
    ) -> dict:
        conflicts = self.list_appointments(
            employee_id=employee_id,
            status=AppointmentStatus.SCHEDULED,
            start_from=scheduled_start,
            end_before=scheduled_end,
            limit=1,
        )
        return {
            "employee_id": employee_id,
            "available": len(conflicts) == 0,
            "scheduled_start": scheduled_start.isoformat(),
            "scheduled_end": scheduled_end.isoformat(),
        }

    def _finalize_appointment(
        self,
        *,
        appointment_id: int,
        new_status: AppointmentStatus,
    ) -> AppointmentModel:
        if not has_permission(
            self.current_user,
            Permission.APPOINTMENT_UPDATE,
        ):
            raise AppointmentPermissionDeniedError(
                "You do not have permission to update appointments."
            )

        appointment = self.repository.get_by_id_for_update(appointment_id)
        if appointment is None:
            raise AppointmentNotFoundError("Appointment not found.")

        if not self._can_manage_appointment(appointment):
            raise AppointmentPermissionDeniedError(
                "You cannot manage this appointment."
            )

        if appointment.status != AppointmentStatus.SCHEDULED:
            raise AppointmentConflictError(
                "Only scheduled appointments can be finalized."
            )

        if new_status not in {
            AppointmentStatus.COMPLETED,
            AppointmentStatus.NO_SHOW,
        }:
            raise AppointmentValidationError("Invalid final appointment status.")

        if appointment.scheduled_end > datetime.now(timezone.utc):
            raise AppointmentValidationError("The appointment has not ended yet.")

        return self.repository.update_status(
            appointment=appointment,
            status=new_status,
        )

    def complete_appointment(
        self,
        *,
        appointment_id: int,
    ) -> AppointmentModel:
        return self._finalize_appointment(
            appointment_id=appointment_id,
            new_status=AppointmentStatus.COMPLETED,
        )

    def mark_no_show(
        self,
        *,
        appointment_id: int,
    ) -> AppointmentModel:
        return self._finalize_appointment(
            appointment_id=appointment_id,
            new_status=AppointmentStatus.NO_SHOW,
        )
