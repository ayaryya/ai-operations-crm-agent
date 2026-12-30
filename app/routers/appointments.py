from datetime import datetime
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
)
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.agent.tools import appointment_tools
from app.integrations.n8n.appointment_dispatch_service import (
    AppointmentAutomationService,
)
from app.integrations.n8n.client import N8NClient
from app.integrations.n8n.notification_service import NotificationAutomationService
from app.models.employee import EmployeeModel
from app.database import get_db
from app.security.auth_dependencies import get_current_user
from app.models.appointment import (
    AppointmentModel,
    AppointmentStatus,
)
from app.models.user import UserModel
from app.services.appointment_service import (
    AppointmentService,
    AppointmentLeadNotFoundError,
    AppointmentNotFoundError,
    AppointmentPermissionDeniedError,
    AppointmentValidationError,
    AppointmentConflictError,
)
from app.repositories.appointment_repository import (
    AppointmentRepository,
)
from app.repositories.lead_repository import (
    LeadRepository,
)

router = APIRouter(
    prefix="/appointments",
    tags=["appointments"],
)


def get_appointment_service(
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
) -> AppointmentService:
    return AppointmentService(
        repository=AppointmentRepository(db),
        lead_repository=LeadRepository(db),
        current_user=current_user,
    )


def serialize_appointment(
    appointment: AppointmentModel,
) -> dict:
    return {
        "automation_archived": appointment.automation_archived_at is not None,
        "id": appointment.id,
        "lead_id": appointment.lead_id,
        "employee_id": appointment.employee_id,
        "scheduled_start": appointment.scheduled_start,
        "scheduled_end": appointment.scheduled_end,
        "status": appointment.status.value,
        "notes": appointment.notes,
        "calendar_sync_status": (appointment.calendar_sync_status.value),
        "google_event_id": appointment.google_event_id,
        "created_at": appointment.created_at,
        "updated_at": appointment.updated_at,
    }


ERROR_CODES = {
    AppointmentNotFoundError: 404,
    AppointmentLeadNotFoundError: 404,
    AppointmentPermissionDeniedError: 403,
    AppointmentValidationError: 400,
    AppointmentConflictError: 409,
}


def execute_appointment_action(action, **kwargs):
    try:
        return action(**kwargs)

    except tuple(ERROR_CODES) as exc:
        raise HTTPException(
            status_code=ERROR_CODES[type(exc)],
            detail=str(exc),
        ) from exc


class ScheduleRequest(BaseModel):
    scheduled_start: AwareDatetime
    scheduled_end: AwareDatetime
    notes: str | None = Field(
        default=None,
        max_length=5000,
    )


class CreateAppointmentRequest(ScheduleRequest):
    lead_id: int = Field(gt=0)


def automations(
    service: AppointmentService,
) -> tuple:
    try:
        client = N8NClient()
    except RuntimeError:  # n8n is not configured; the change is still saved.
        return None, None
    return (
        AppointmentAutomationService(
            n8n_client=client,
            appointment_repository=service.repository,
            lead_repository=service.lead_repository,
        ),
        NotificationAutomationService(
            n8n_client=client,
        ),
    )


async def run_with_calendar(action, **kwargs):
    """The same path as the assistant: save, then ask n8n to update the calendar."""
    try:
        result = await action(**kwargs)
    except tuple(ERROR_CODES) as exc:
        raise HTTPException(
            status_code=ERROR_CODES[type(exc)],
            detail=str(exc),
        ) from exc
    return {
        "id": result["id"],
        "status": result["status"],
        "calendar_started": result["automation"]["started"],
    }


@router.post(
    "",
    status_code=201,
)
async def create_appointment(
    request: CreateAppointmentRequest,
    service: AppointmentService = Depends(get_appointment_service),
):
    calendar, notifications = automations(service)
    return await run_with_calendar(
        appointment_tools.schedule_appointment,
        service=service,
        automation_service=calendar,
        notification_service=notifications,
        lead_repository=service.lead_repository,
        lead_id=request.lead_id,
        scheduled_start=request.scheduled_start.isoformat(),
        scheduled_end=request.scheduled_end.isoformat(),
        notes=request.notes,
    )


@router.post("/{appointment_id}/reschedule")
async def reschedule_appointment(
    appointment_id: int,
    request: ScheduleRequest,
    service: AppointmentService = Depends(get_appointment_service),
):
    return await run_with_calendar(
        appointment_tools.update_appointment,
        service=service,
        automation_service=automations(service)[0],
        appointment_id=appointment_id,
        scheduled_start=request.scheduled_start.isoformat(),
        scheduled_end=request.scheduled_end.isoformat(),
        notes=request.notes,
    )


@router.post("/{appointment_id}/cancel")
async def cancel_appointment(
    appointment_id: int,
    service: AppointmentService = Depends(get_appointment_service),
):
    calendar, notifications = automations(service)
    return await run_with_calendar(
        appointment_tools.cancel_appointment,
        service=service,
        automation_service=calendar,
        notification_service=notifications,
        appointment_id=appointment_id,
    )


@router.get("")
def list_appointments(
    employee_id: int | None = Query(default=None, gt=0),
    lead_id: int | None = Query(default=None, gt=0),
    status: AppointmentStatus | None = None,
    start_from: datetime | None = None,
    end_before: datetime | None = None,
    include_archived: bool = True,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    service: AppointmentService = Depends(get_appointment_service),
):

    appointments = execute_appointment_action(
        service.list_appointments,
        employee_id=employee_id,
        lead_id=lead_id,
        status=status,
        start_from=start_from,
        end_before=end_before,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )

    names = dict(
        service.repository.db.execute(
            select(EmployeeModel.id, EmployeeModel.name).where(
                EmployeeModel.id.in_(
                    {appointment.employee_id for appointment in appointments}
                )
            )
        ).all()
    )
    return {
        "count": len(appointments),
        "limit": limit,
        "offset": offset,
        "items": [
            {
                **serialize_appointment(appointment),
                "lead_name": service.lead_name(appointment),
                "employee_name": names.get(appointment.employee_id),
                "can_change": service.can_change(appointment),
            }
            for appointment in appointments
        ],
    }


@router.get("/availability")
def check_employee_availability(
    scheduled_start: datetime,
    scheduled_end: datetime,
    employee_id: int = Query(gt=0),
    service: AppointmentService = Depends(get_appointment_service),
):

    return execute_appointment_action(
        service.check_employee_availability,
        employee_id=employee_id,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
    )


@router.post("/{appointment_id}/complete")
def complete_appointment(
    appointment_id: int,
    service: AppointmentService = Depends(get_appointment_service),
):

    appointment = execute_appointment_action(
        service.complete_appointment,
        appointment_id=appointment_id,
    )

    return serialize_appointment(appointment)


@router.post("/{appointment_id}/no-show")
def mark_no_show(
    appointment_id: int,
    service: AppointmentService = Depends(get_appointment_service),
):

    appointment = execute_appointment_action(
        service.mark_no_show,
        appointment_id=appointment_id,
    )

    return serialize_appointment(appointment)
