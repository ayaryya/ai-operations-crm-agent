from datetime import datetime
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
)
from sqlalchemy.orm import Session
from app.database import get_db
from app.security.auth_dependencies import get_current_user
from app.models.appointment import (
    AppointmentModel,
    AppointmentStatus,
)
from app.models.user import UserModel
from app.services.appointment_service import (
    AppointmentService,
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


def execute_appointment_action(action, **kwargs):
    try:
        return action(**kwargs)

    except AppointmentNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except AppointmentPermissionDeniedError as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    except AppointmentValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc

    except AppointmentConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc


@router.get("")
def list_appointments(
    employee_id: int | None = Query(default=None, gt=0),
    lead_id: int | None = Query(default=None, gt=0),
    status: AppointmentStatus | None = None,
    start_from: datetime | None = None,
    end_before: datetime | None = None,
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
        limit=limit,
        offset=offset,
    )

    return {
        "count": len(appointments),
        "limit": limit,
        "offset": offset,
        "items": [serialize_appointment(appointment) for appointment in appointments],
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
