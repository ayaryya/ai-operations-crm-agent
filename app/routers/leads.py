from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.agent.tools.lead_tools import assign_lead, auto_assign_lead
from app.database import get_db
from app.integrations.n8n.client import N8NClient
from app.integrations.n8n.notification_service import NotificationAutomationService
from app.models.lead import LeadModel, LeadSource, LeadStatus
from app.models.user import UserModel, UserRole
from app.repositories.account_repository import AccountRepository
from app.repositories.opportunity_repository import OpportunityRepository
from app.repositories.product_repository import ProductRepository
from app.services.lead_conversion_service import (
    LeadConversionAccountNotFoundError,
    LeadConversionError,
    LeadConversionPermissionError,
    LeadConversionProductNotFoundError,
    LeadConversionService,
)
from app.repositories.employee_repository import EmployeeRepository
from app.repositories.lead_repository import LeadRepository
from app.security.auth_dependencies import get_current_user
from app.security.permissions import Permission, has_permission
from app.services.lead_service import (
    DuplicateLeadError,
    InvalidLeadAssignmentError,
    InvalidLeadStatusTransitionError,
    LeadAccessDeniedError,
    LeadAssigneeAmbiguousError,
    LeadAssigneeNotFoundError,
    LeadAssignmentDeniedError,
    LeadNotFoundError,
    LeadService,
    LeadValidationError,
    NoAvailableSalesAgentError,
)

router = APIRouter(
    prefix="/leads",
    tags=["Leads"],
)

ERROR_CODES = {
    LeadNotFoundError: 404,
    LeadAccessDeniedError: 403,
    LeadAssignmentDeniedError: 403,
    LeadValidationError: 400,
    LeadAssigneeNotFoundError: 404,
    DuplicateLeadError: 409,
    InvalidLeadStatusTransitionError: 409,
    InvalidLeadAssignmentError: 409,
    LeadAssigneeAmbiguousError: 409,
    NoAvailableSalesAgentError: 409,
    LeadConversionPermissionError: 403,
    LeadConversionProductNotFoundError: 404,
    LeadConversionAccountNotFoundError: 404,
    LeadConversionError: 409,
}


class CreateLeadRequest(BaseModel):
    full_name: str = Field(
        min_length=1,
        max_length=255,
    )
    email: str | None = Field(
        default=None,
        max_length=255,
    )
    phone: str | None = Field(
        default=None,
        max_length=50,
    )
    company_name: str | None = Field(
        default=None,
        max_length=255,
    )
    source: LeadSource = LeadSource.MANUAL
    notes: str | None = Field(
        default=None,
        max_length=5000,
    )


class EditLeadRequest(BaseModel):
    """Fields left out stay as they are."""

    full_name: str = Field(
        default="",
        min_length=1,
        max_length=255,
    )
    email: str | None = Field(
        default=None,
        max_length=255,
    )
    phone: str | None = Field(
        default=None,
        max_length=50,
    )
    company_name: str | None = Field(
        default=None,
        max_length=255,
    )
    notes: str | None = Field(
        default=None,
        max_length=5000,
    )


class LeadStatusRequest(BaseModel):
    status: Literal["contacted", "qualified", "disqualified"]


class LeadAssignRequest(BaseModel):
    employee_name: str | None = Field(
        default=None,
        max_length=200,
        description="Leave out to let the system choose.",
    )


class ConvertRequest(BaseModel):
    product_name: str = Field(
        min_length=1,
        max_length=200,
    )
    account_name: str | None = Field(
        default=None,
        max_length=200,
    )
    create_account: bool = Field(
        default=False,
        description="Add the company when it is not known yet.",
    )


class FollowUpRequest(BaseModel):
    at: AwareDatetime | None = Field(
        description="When to prepare a follow-up draft; null stops the follow-up.",
    )


def get_lead_service(
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
) -> LeadService:
    return LeadService(
        repository=LeadRepository(db),
        employee_repository=EmployeeRepository(db),
        current_user=current_user,
    )


def as_http_error(
    exc: Exception,
) -> HTTPException:
    return HTTPException(
        status_code=ERROR_CODES[type(exc)],
        detail=str(exc),
    )


def _is_ready(
    lead: LeadModel,
    user: UserModel,
    permission: Permission,
) -> bool:
    """Qualified and assigned; a sales agent may only act on their own leads."""
    return (
        lead.status == LeadStatus.QUALIFIED
        and lead.assigned_employee_id is not None
        and has_permission(
            user,
            permission,
        )
        and (
            user.role != UserRole.SALES_AGENT
            or user.employee_id == lead.assigned_employee_id
        )
    )


def serialize_lead(
    lead: LeadModel,
    employee: str | None,
    service: LeadService,
) -> dict:
    return {
        "id": lead.id,
        "full_name": lead.full_name,
        "email": lead.email,
        "phone": lead.phone,
        "company_name": lead.company_name,
        "source": lead.source.value,
        "status": lead.status.value,
        "assigned_employee_id": lead.assigned_employee_id,
        "assigned_employee": employee,
        "notes": lead.notes,
        "created_at": lead.created_at,
        "last_contacted_at": lead.last_contacted_at,
        "next_follow_up_at": lead.next_follow_up_at,
        # What this user may do next, so the page does not repeat the rules.
        "next_statuses": sorted(
            status.value
            for status in service.ALLOWED_STATUS_TRANSITIONS.get(lead.status, ())
        ),
        "can_assign": lead.status == LeadStatus.QUALIFIED
        and has_permission(
            service.current_user,
            Permission.LEAD_ASSIGN,
        ),
        "can_follow_up": service.can_follow_up(lead),
        "can_schedule": _is_ready(
            lead,
            service.current_user,
            Permission.APPOINTMENT_CREATE,
        ),
        "can_convert": _is_ready(
            lead,
            service.current_user,
            Permission.LEAD_CONVERT,
        ),
        "can_email": bool(lead.email)
        and has_permission(
            service.current_user,
            Permission.EMAIL_PREPARE,
        ),
    }


@router.get("")
def list_leads(
    status: LeadStatus | None = None,
    search: str | None = Query(
        default=None,
        max_length=100,
    ),
    only: Literal["due", "unassigned"] | None = None,
    limit: int = Query(
        default=25,
        ge=1,
        le=100,
    ),
    offset: int = Query(
        default=0,
        ge=0,
    ),
    service: LeadService = Depends(get_lead_service),
):
    try:
        rows, total = service.list_leads(
            status=status,
            search=search,
            limit=limit,
            offset=offset,
            only=only,
        )
    except tuple(ERROR_CODES) as exc:
        raise as_http_error(exc) from exc
    return {
        "count": len(rows),
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [serialize_lead(lead, employee, service) for lead, employee in rows],
    }


@router.post(
    "",
    status_code=201,
)
def create_lead(
    request: CreateLeadRequest,
    service: LeadService = Depends(get_lead_service),
):
    if not has_permission(
        service.current_user,
        Permission.LEAD_CREATE,
    ):
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to create leads.",
        )
    try:
        return {"id": service.create_lead(**request.model_dump()).id}
    except tuple(ERROR_CODES) as exc:
        raise as_http_error(exc) from exc


@router.post("/{lead_id}/edit")
def edit_lead(
    lead_id: int,
    request: EditLeadRequest,
    service: LeadService = Depends(get_lead_service),
):
    try:
        return {
            "id": service.update_details(
                lead_id=lead_id,
                **request.model_dump(exclude_unset=True),
            ).id
        }
    except tuple(ERROR_CODES) as exc:
        raise as_http_error(exc) from exc


@router.post("/{lead_id}/status")
def change_lead_status(
    lead_id: int,
    request: LeadStatusRequest,
    service: LeadService = Depends(get_lead_service),
):
    try:
        lead = service.change_status(
            lead_id=lead_id,
            new_status=LeadStatus(request.status),
        )
    except tuple(ERROR_CODES) as exc:
        raise as_http_error(exc) from exc
    return {"id": lead.id, "status": lead.status.value}


@router.post("/{lead_id}/follow-up")
def schedule_lead_follow_up(
    lead_id: int,
    request: FollowUpRequest,
    service: LeadService = Depends(get_lead_service),
):
    try:
        lead = service.schedule_follow_up(
            lead_id=lead_id,
            at=request.at,
        )
    except tuple(ERROR_CODES) as exc:
        raise as_http_error(exc) from exc
    return {"id": lead.id, "next_follow_up_at": lead.next_follow_up_at}


@router.post(
    "/{lead_id}/convert",
    status_code=201,
)
def convert_lead(
    lead_id: int,
    request: ConvertRequest,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    service = LeadConversionService(
        db=db,
        lead_repository=LeadRepository(db),
        opportunity_repository=OpportunityRepository(db),
        product_repository=ProductRepository(db),
        account_repository=AccountRepository(db),
        current_user=current_user,
    )
    try:
        _, opportunity = service.convert(
            lead_id=lead_id,
            **request.model_dump(),
        )
    except tuple(ERROR_CODES) as exc:
        raise as_http_error(exc) from exc
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail="This company was just added. Try again.",
        ) from exc
    return {
        "external_id": opportunity.external_id,
        "deal_stage": opportunity.deal_stage,
    }


@router.post("/{lead_id}/assign")
async def assign_lead_to_employee(
    lead_id: int,
    request: LeadAssignRequest,
    service: LeadService = Depends(get_lead_service),
):
    try:
        if not request.employee_name:
            return auto_assign_lead(
                service=service,
                lead_id=lead_id,
            )
        try:
            notification_service = NotificationAutomationService(
                n8n_client=N8NClient(),
            )
        except RuntimeError:
            notification_service = None
        return await assign_lead(
            service=service,
            notification_service=notification_service,
            lead_id=lead_id,
            employee_name=request.employee_name,
        )
    except tuple(ERROR_CODES) as exc:
        raise as_http_error(exc) from exc
