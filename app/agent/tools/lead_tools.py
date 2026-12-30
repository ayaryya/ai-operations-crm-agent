from app.agent.record_lookup import match_search

from app.models.lead import (
    LeadModel,
    LeadSource,
    LeadStatus,
)
from app.services.lead_service import (
    LeadAssigneeNotFoundError,
    LeadService,
)
import logging

logger = logging.getLogger(__name__)


def create_lead(
    service: LeadService,
    full_name: str,
    email: str | None = None,
    phone: str | None = None,
    company_name: str | None = None,
    source: str = "manual",
    notes: str | None = None,
) -> dict:
    try:
        lead_source = LeadSource(source)
    except ValueError as exc:
        raise ValueError(f"Invalid lead source: {source}") from exc

    lead = service.create_lead(
        full_name=full_name,
        email=email,
        phone=phone,
        company_name=company_name,
        source=lead_source,
        notes=notes,
    )

    return {
        "id": lead.id,
        "full_name": lead.full_name,
        "email": lead.email,
        "phone": lead.phone,
        "company_name": lead.company_name,
        "source": lead.source.value,
        "status": lead.status.value,
        "assigned_employee_id": lead.assigned_employee_id,
        "created_by_user_id": lead.created_by_user_id,
        "notes": lead.notes,
        "created_at": lead.created_at,
    }


def list_leads(
    service: LeadService,
    status: str | None = None,
    search: str | None = None,
    limit: int = 20,
    offset: int = 0,
    unassigned: bool = False,
    employee_name: str | None = None,
    employee_id: int | None = None,
) -> dict:
    try:
        lead_status = LeadStatus(str(status).lower()) if status else None
    except ValueError as exc:
        raise ValueError(f"Invalid lead status: {status}") from exc
    limit, offset = min(max(int(limit), 1), 50), max(int(offset), 0)
    only = "no_employee" if unassigned else None
    employee_ids = [int(employee_id)] if employee_id is not None else None
    if employee_name:
        employee_ids = [
            employee.id
            for employee in service.employee_repository.find_by_name(
                employee_name.strip()
            )
        ]
        if not employee_ids:
            raise LeadAssigneeNotFoundError("Employee not found.")
    rows, total = service.list_leads(
        status=lead_status,
        search=search,
        limit=limit,
        offset=offset,
        only=only,
        employee_ids=employee_ids,
    )
    if (
        search
        and not total
        and (ids := [row.id for row in match_search(search, service.list_names())])
    ):
        # The name may be saved in the other alphabet.
        rows, total = service.list_leads(
            status=lead_status,
            ids=ids,
            limit=limit,
            offset=offset,
            only=only,
            employee_ids=employee_ids,
        )
    items = [
        {
            "lead_id": lead.id,
            "full_name": lead.full_name,
            "company_name": lead.company_name,
            "status": lead.status.value,
            "assigned_employee": employee,
            "email": lead.email,
            "phone": lead.phone,
            "next_follow_up_at": lead.next_follow_up_at,
        }
        for lead, employee in rows
    ]
    return {
        "items": items,
        "count": len(items),
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def _lead_status_result(
    lead: LeadModel,
) -> dict:
    return {
        "id": lead.id,
        "full_name": lead.full_name,
        "status": lead.status.value,
        "assigned_employee_id": (lead.assigned_employee_id),
        "created_by_user_id": (lead.created_by_user_id),
        "updated_at": lead.updated_at,
    }


def mark_lead_contacted(
    service: LeadService,
    lead_id: int,
) -> dict:
    lead = service.change_status(
        lead_id=lead_id,
        new_status=LeadStatus.CONTACTED,
    )
    return _lead_status_result(lead)


def qualify_lead(
    service: LeadService,
    lead_id: int,
) -> dict:
    lead = service.change_status(
        lead_id=lead_id,
        new_status=LeadStatus.QUALIFIED,
    )
    return _lead_status_result(lead)


def disqualify_lead(
    service: LeadService,
    lead_id: int,
) -> dict:
    lead = service.change_status(
        lead_id=lead_id,
        new_status=LeadStatus.DISQUALIFIED,
    )
    return _lead_status_result(lead)


async def assign_lead(
    service: LeadService,
    lead_id: int,
    employee_name: str,
    notification_service=None,
) -> dict:
    lead = service.assign_lead(
        lead_id=lead_id,
        employee_name=employee_name,
    )

    notification_started = False
    notification_error = None

    if notification_service is not None:
        try:
            await notification_service.lead_assigned(
                lead_id=lead.id,
                lead_name=lead.full_name,
                employee_id=lead.assigned_employee_id,
                employee_name=employee_name,
            )
            notification_started = True

        except Exception as exc:
            logger.exception("Failed to trigger lead assignment notification")
            notification_error = str(exc)

    return {
        "id": lead.id,
        "full_name": lead.full_name,
        "status": lead.status.value,
        "assigned_employee_id": lead.assigned_employee_id,
        "notification": {
            "started": notification_started,
            "error": notification_error,
        },
    }


def auto_assign_lead(
    service: LeadService,
    lead_id: int,
) -> dict:
    lead = service.auto_assign_lead(lead_id=lead_id)
    return {
        "id": lead.id,
        "full_name": lead.full_name,
        "status": lead.status.value,
        "assigned_employee_id": (lead.assigned_employee_id),
    }
