from datetime import datetime
from app.integrations.n8n.appointment_dispatch_service import (
    AppointmentAutomationService,
)
from app.integrations.n8n.client import N8NIntegrationError
from app.integrations.n8n.notification_service import NotificationAutomationService
from app.repositories.employee_repository import EmployeeRepository
from app.repositories.lead_repository import LeadRepository
from app.services.lead_service import (
    LeadAssigneeAmbiguousError,
    LeadAssigneeNotFoundError,
)
from app.models.appointment import (
    AppointmentModel,
    AppointmentStatus,
)
from app.services.appointment_service import (
    AppointmentService,
    AppointmentValidationError,
)


async def schedule_appointment(
    service: AppointmentService,
    automation_service: AppointmentAutomationService | None,
    lead_id: int,
    scheduled_start: str,
    scheduled_end: str,
    notification_service: NotificationAutomationService | None,
    lead_repository: LeadRepository,
    notes: str | None = None,
) -> dict:
    try:
        start_datetime = datetime.fromisoformat(scheduled_start)
        end_datetime = datetime.fromisoformat(scheduled_end)
    except ValueError as exc:
        raise ValueError("Appointment dates must use ISO 8601 format.") from exc

    appointment = service.schedule_appointment(
        lead_id=lead_id,
        scheduled_start=start_datetime,
        scheduled_end=end_datetime,
        notes=notes,
    )
    lead = lead_repository.get_by_id(appointment.lead_id)

    notification_started = False
    notification_error = None

    if notification_service is not None and lead is not None:
        try:
            await notification_service.appointment_created(
                appointment_id=(appointment.id),
                lead_id=lead.id,
                lead_name=lead.full_name,
                employee_id=(appointment.employee_id),
                scheduled_start=(appointment.scheduled_start.isoformat()),
                scheduled_end=(appointment.scheduled_end.isoformat()),
            )
            notification_started = True

        except N8NIntegrationError as exc:
            notification_error = str(exc)

    automation_started = False
    automation_error = None

    # n8n automation
    if automation_service is None:
        automation_error = "n8n automation is not configured."
    else:
        try:
            appointment = await automation_service.dispatch(
                appointment_id=appointment.id
            )
            automation_started = True
        except N8NIntegrationError as exc:
            automation_error = str(exc)

    return {
        "id": appointment.id,
        "lead_id": appointment.lead_id,
        "employee_id": appointment.employee_id,
        "scheduled_start": (appointment.scheduled_start.isoformat()),
        "scheduled_end": (appointment.scheduled_end.isoformat()),
        "status": appointment.status.value,
        "notification": {
            "started": notification_started,
            "error": notification_error,
        },
        "automation": {
            "started": automation_started,
            "calendar_sync_status": (appointment.calendar_sync_status.value),
            "error": automation_error,
        },
    }


async def update_appointment(
    service: AppointmentService,
    automation_service: AppointmentAutomationService | None,
    appointment_id: int,
    scheduled_start: str,
    scheduled_end: str,
    notes: str | None = None,
) -> dict:
    try:
        start_datetime = datetime.fromisoformat(scheduled_start)
        end_datetime = datetime.fromisoformat(scheduled_end)
    except ValueError as exc:
        raise ValueError("Appointment dates must use ISO 8601 format.") from exc

    appointment = service.update_appointment(
        appointment_id=appointment_id,
        scheduled_start=start_datetime,
        scheduled_end=end_datetime,
        notes=notes,
    )

    automation_started = False
    automation_error = None

    if automation_service is None:
        automation_error = "n8n automation is not configured."
    else:
        try:
            appointment = await automation_service.dispatch_update(
                appointment_id=appointment.id
            )
            automation_started = True
        except N8NIntegrationError as exc:
            automation_error = str(exc)

    return {
        "id": appointment.id,
        "status": appointment.status.value,
        "scheduled_start": (appointment.scheduled_start.isoformat()),
        "scheduled_end": (appointment.scheduled_end.isoformat()),
        "automation": {
            "started": automation_started,
            "calendar_sync_status": (appointment.calendar_sync_status.value),
            "error": automation_error,
        },
    }


async def cancel_appointment(
    service: AppointmentService,
    automation_service: AppointmentAutomationService | None,
    notification_service=None,
    lead_repository=None,
    appointment_id: int = 0,
) -> dict:
    appointment = service.cancel_appointment(appointment_id=appointment_id)

    notification_started = False
    notification_error = None
    if notification_service is not None:
        try:
            await notification_service.appointment_cancelled(
                appointment_id=(appointment.id),
                lead_id=(appointment.lead_id),
            )
            notification_started = True

        except N8NIntegrationError as exc:
            notification_error = str(exc)

    automation_started = False
    automation_error = None

    if automation_service is None:
        automation_error = "n8n automation is not configured."
    else:
        try:
            appointment = await automation_service.dispatch_cancel(
                appointment_id=appointment.id
            )
            automation_started = True
        except N8NIntegrationError as exc:
            automation_error = str(exc)

    return {
        "id": appointment.id,
        "status": appointment.status.value,
        "google_event_id": appointment.google_event_id,
        "notification": {
            "started": notification_started,
            "error": notification_error,
        },
        "automation": {
            "started": automation_started,
            "calendar_sync_status": (appointment.calendar_sync_status.value),
            "error": automation_error,
        },
    }


def _serialize_appointment(
    appointment: AppointmentModel,
) -> dict:

    return {
        "appointment_id": appointment.id,
        "lead_id": appointment.lead_id,
        "employee_id": appointment.employee_id,
        "scheduled_start": (appointment.scheduled_start.isoformat()),
        "scheduled_end": (appointment.scheduled_end.isoformat()),
        "status": appointment.status.value,
        "notes": appointment.notes,
        "calendar_sync_status": (appointment.calendar_sync_status.value),
    }


def list_appointments(
    service: AppointmentService,
    employee_id: int | None = None,
    lead_id: int | None = None,
    status: str | None = None,
    start_from: str | None = None,
    end_before: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:

    appointment_status = None

    if status is not None:
        try:
            appointment_status = AppointmentStatus[status.upper()]

        except KeyError as exc:
            raise AppointmentValidationError("Invalid appointment status.") from exc

    appointments = service.list_appointments(
        employee_id=employee_id,
        lead_id=lead_id,
        status=appointment_status,
        start_from=(
            datetime.fromisoformat(start_from) if start_from is not None else None
        ),
        end_before=(
            datetime.fromisoformat(end_before) if end_before is not None else None
        ),
        limit=limit,
        offset=offset,
    )

    return {
        "count": len(appointments),
        "limit": limit,
        "offset": offset,
        "items": [_serialize_appointment(appointment) for appointment in appointments],
    }


def check_employee_availability(
    service: AppointmentService,
    scheduled_start: str,
    scheduled_end: str,
    employee_id: int | None = None,
    employee_name: str | None = None,
    employee_repository: EmployeeRepository | None = None,
) -> dict:

    # A name wins over an ID: the model may guess an ID next to a name.
    if employee_name is not None and employee_name.strip():
        employees = employee_repository.find_by_name(employee_name.strip())
        if not employees:
            raise LeadAssigneeNotFoundError("Employee not found.")
        if len(employees) > 1:
            raise LeadAssigneeAmbiguousError(
                "More than one employee matches this name."
            )
        employee_id = employees[0].id

    if employee_id is None:
        raise AppointmentValidationError("An employee name or ID is required.")

    return service.check_employee_availability(
        employee_id=employee_id,
        scheduled_start=datetime.fromisoformat(scheduled_start),
        scheduled_end=datetime.fromisoformat(scheduled_end),
    )


def complete_appointment(
    service: AppointmentService,
    appointment_id: int,
) -> dict:

    appointment = service.complete_appointment(
        appointment_id=appointment_id,
    )

    return _serialize_appointment(appointment)


def mark_no_show(
    service: AppointmentService,
    appointment_id: int,
) -> dict:

    appointment = service.mark_no_show(
        appointment_id=appointment_id,
    )

    return _serialize_appointment(appointment)
