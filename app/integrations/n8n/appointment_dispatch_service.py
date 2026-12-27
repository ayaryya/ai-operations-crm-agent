from app.integrations.n8n.client import (
    N8NClient,
    N8NIntegrationError,
)
from app.repositories.appointment_repository import (
    AppointmentRepository,
    CalendarDispatchConflict,
)
from app.repositories.lead_repository import (
    LeadRepository,
)
from app.models.appointment import (
    AppointmentModel,
    CalendarSyncStatus,
)


class CalendarDispatchSkipped(Exception):
    pass


class AppointmentAutomationService:
    def __init__(
        self,
        *,
        n8n_client: N8NClient,
        appointment_repository: (AppointmentRepository),
        lead_repository: LeadRepository,
    ):
        self.n8n_client = n8n_client
        self.appointment_repository = appointment_repository
        self.lead_repository = lead_repository

    async def dispatch(
        self,
        *,
        appointment_id: int,
        retry_claim: tuple[int, int] | None = None,
    ):
        appointment = self.appointment_repository.get_by_id(appointment_id)
        if appointment is None:
            raise N8NIntegrationError("Appointment not found.")

        lead = self.lead_repository.get_by_id(appointment.lead_id)
        if lead is None:
            raise N8NIntegrationError("Lead not found.")

        appointment = self._prepare_dispatch(
            appointment=appointment,
            operation="create",
            retry_claim=retry_claim,
        )
        expected_version = appointment.calendar_sync_version
        expected_attempts = appointment.calendar_sync_version_attempts
        try:
            await self.n8n_client.send_appointment_created(
                appointment_id=(appointment.id),
                lead_id=lead.id,
                lead_name=lead.full_name,
                employee_id=(appointment.employee_id),
                sync_attempt=expected_attempts,
                scheduled_start=(appointment.scheduled_start.isoformat()),
                scheduled_end=(appointment.scheduled_end.isoformat()),
                notes=appointment.notes,
                sync_version=expected_version,
            )

        except N8NIntegrationError as exc:
            self.appointment_repository.mark_calendar_sync_failed_if_current(
                appointment_id=appointment_id,
                expected_version=expected_version,
                expected_operation="create",
                expected_attempts=expected_attempts,
                error=str(exc),
            )
            raise

        # n8n may already have called us back.          Refresh the object from the database.
        self.appointment_repository.refresh(appointment)
        return appointment

    async def dispatch_update(
        self,
        *,
        appointment_id: int,
        retry_claim: tuple[int, int] | None = None,
    ):
        appointment = self.appointment_repository.get_by_id(appointment_id)
        if appointment is None:
            raise N8NIntegrationError("Appointment not found.")

        lead = self.lead_repository.get_by_id(appointment.lead_id)
        if lead is None:
            raise N8NIntegrationError("Lead not found.")

        appointment = self._prepare_dispatch(
            appointment=appointment,
            operation="update",
            retry_claim=retry_claim,
        )
        expected_version = appointment.calendar_sync_version
        expected_attempts = appointment.calendar_sync_version_attempts
        try:
            await self.n8n_client.send_appointment_updated(
                appointment_id=appointment.id,
                lead_id=lead.id,
                lead_name=lead.full_name,
                employee_id=appointment.employee_id,
                google_event_id=appointment.google_event_id,
                sync_attempt=expected_attempts,
                google_calendar_id=appointment.google_calendar_id,
                scheduled_start=appointment.scheduled_start.isoformat(),
                scheduled_end=appointment.scheduled_end.isoformat(),
                notes=appointment.notes,
                sync_version=expected_version,
            )

        except N8NIntegrationError as exc:
            self.appointment_repository.mark_calendar_sync_failed_if_current(
                appointment_id=appointment_id,
                expected_version=expected_version,
                expected_operation="update",
                expected_attempts=expected_attempts,
                error=str(exc),
            )
            raise

        self.appointment_repository.refresh(appointment)
        return appointment

    async def dispatch_cancel(
        self,
        *,
        appointment_id: int,
        retry_claim: tuple[int, int] | None = None,
    ):
        appointment = self.appointment_repository.get_by_id(appointment_id)
        if appointment is None:
            raise N8NIntegrationError("Appointment not found.")

        appointment = self._prepare_dispatch(
            appointment=appointment,
            operation="cancel",
            retry_claim=retry_claim,
        )
        expected_version = appointment.calendar_sync_version
        expected_attempts = appointment.calendar_sync_version_attempts
        try:
            await self.n8n_client.send_appointment_cancelled(
                appointment_id=appointment.id,
                google_event_id=appointment.google_event_id,
                google_calendar_id=appointment.google_calendar_id,
                sync_version=expected_version,
                sync_attempt=expected_attempts,
            )

        except N8NIntegrationError as exc:
            self.appointment_repository.mark_calendar_sync_failed_if_current(
                appointment_id=appointment_id,
                expected_version=expected_version,
                expected_operation="cancel",
                expected_attempts=expected_attempts,
                error=str(exc),
            )
            raise

        self.appointment_repository.refresh(appointment)
        return appointment

    def _prepare_dispatch(
        self,
        *,
        appointment: AppointmentModel,
        operation: str,
        retry_claim: tuple[int, int] | None,
    ) -> AppointmentModel:
        if getattr(appointment, "automation_archived_at", None) is not None:
            raise CalendarDispatchSkipped("Archived automation cannot be dispatched.")
        if retry_claim is None:
            try:
                self.appointment_repository.mark_calendar_sync_started(
                    appointment=appointment,
                )
            except CalendarDispatchConflict as exc:
                raise CalendarDispatchSkipped(str(exc)) from exc
            return appointment

        expected_version, expected_attempts = retry_claim

        self.appointment_repository.refresh(appointment)

        if (
            getattr(appointment, "automation_archived_at", None) is not None
            or appointment.calendar_sync_version != expected_version
            or appointment.calendar_sync_version_attempts != expected_attempts
            or appointment.calendar_sync_operation != operation
            or appointment.calendar_sync_status != CalendarSyncStatus.PENDING
        ):
            raise CalendarDispatchSkipped("Calendar retry claim is no longer current.")

        return appointment
