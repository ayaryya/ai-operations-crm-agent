import re
from sqlalchemy import select
import hmac
import os
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy.orm import Session
from app.database import get_db
from app.repositories.appointment_repository import (
    AppointmentRepository,
)
from app.models.appointment import (
    CalendarSyncStatus,
    AppointmentModel,
)
from app.models.employee import (
    EmployeeModel,
)
from app.models.user import (
    UserModel,
)
from app.repositories.outbound_email_repository import (
    OutboundEmailRepository,
    EmailStateConflict,
)
from app.schemas.n8n import (
    CalendarSyncResultRequest,
    EmailSendResultRequest,
    PrepareFollowUpRequest,
)
from datetime import (
    datetime,
    timedelta,
    timezone,
)
from app.repositories.lead_repository import (
    LeadRepository,
)
from app.services.follow_up_helpers import (
    build_follow_up_idempotency_key,
)
from app.integrations.n8n.notification_service import NotificationAutomationService
from app.integrations.n8n.client import (
    N8NClient,
    N8NIntegrationError,
)
from app.services.calendar_retry_service import (
    CalendarRetryService,
)
from app.integrations.n8n.appointment_dispatch_service import (
    AppointmentAutomationService,
)

router = APIRouter(
    prefix="/integrations/n8n",
    tags=["n8n"],
)


def verify_n8n_secret(
    http_request: Request,
    x_internal_secret: str | None = Header(
        default=None,
        alias="X-Internal-Secret",
    ),
):
    expected_secret = os.getenv("N8N_SHARED_SECRET")
    if not expected_secret:
        raise HTTPException(
            status_code=500,
            detail=("n8n shared secret is not configured."),
        )

    if x_internal_secret is None or not hmac.compare_digest(
        x_internal_secret,
        expected_secret,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid internal secret.",
        )
    http_request.state.audit_actor = "service:n8n"


@router.post(
    "/appointments/{appointment_id}/calendar-result",
)
async def calendar_sync_result(
    appointment_id: int,
    request: CalendarSyncResultRequest,
    db: Session = Depends(get_db),
    _: None = Depends(verify_n8n_secret),
):
    repository = AppointmentRepository(db)
    appointment = db.scalar(
        select(AppointmentModel)
        .where(AppointmentModel.id == appointment_id)
        .with_for_update()
    )
    if appointment is None:
        raise HTTPException(
            status_code=404,
            detail="Appointment not found.",
        )
    if appointment.automation_archived_at is not None:
        return {"ok": True, "ignored": True, "reason": "automation_archived"}

    match = re.fullmatch(
        rf"appointment:{appointment.id}:calendar-(create|update|cancel):v([1-9][0-9]*)",
        request.event_id,
    )
    if match is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid automation event ID.",
        )

    operation = match.group(1)
    received_version = int(match.group(2))

    current_version = appointment.calendar_sync_version
    current_operation = appointment.calendar_sync_operation

    # Ignore old callbacks
    if received_version < current_version:
        return {
            "ok": True,
            "appointment_id": appointment.id,
            "ignored": True,
            "reason": "stale_callback",
            "received_version": received_version,
            "current_version": current_version,
        }

    # Reject unknown future versions
    if received_version > current_version:
        raise HTTPException(
            status_code=409,
            detail="Invalid calendar sync version.",
        )

    # Verify operation
    if operation != current_operation:
        raise HTTPException(
            status_code=409,
            detail="Calendar sync operation mismatch.",
        )
    # Verify sync attempt
    if request.sync_attempt < appointment.calendar_sync_version_attempts:
        return {
            "ok": True,
            "appointment_id": appointment.id,
            "ignored": True,
            "reason": "stale_calendar_attempt",
        }

    if request.sync_attempt > appointment.calendar_sync_version_attempts:
        raise HTTPException(
            status_code=409,
            detail="Invalid calendar sync attempt.",
        )
    # Idempotency / late callbacks
    if appointment.calendar_sync_status == CalendarSyncStatus.SYNCED:
        # Late failure must not overwrite a successful synchronization.
        if request.status == "failed":
            return {
                "ok": True,
                "appointment_id": appointment.id,
                "calendar_sync_status": appointment.calendar_sync_status.value,
                "google_event_id": appointment.google_event_id,
                "google_calendar_id": appointment.google_calendar_id,
                "ignored": True,
            }

        # Same success callback received again.
        if (
            request.status == "synced"
            and request.google_event_id == appointment.google_event_id
            and (
                request.google_calendar_id is None
                or request.google_calendar_id == appointment.google_calendar_id
            )
        ):
            return {
                "ok": True,
                "appointment_id": appointment.id,
                "calendar_sync_status": appointment.calendar_sync_status.value,
                "google_event_id": appointment.google_event_id,
                "google_calendar_id": appointment.google_calendar_id,
            }

    # Successful Google Calendar sync
    if request.status == "synced":
        if operation == "create":
            if not request.google_event_id:
                raise HTTPException(
                    status_code=400,
                    detail=("google_event_id is required for calendar creation."),
                )

            appointment = repository.mark_calendar_synced(
                appointment=appointment,
                google_event_id=request.google_event_id,
                google_calendar_id=request.google_calendar_id,
            )

        elif operation == "update":
            google_event_id = request.google_event_id or appointment.google_event_id
            google_calendar_id = (
                request.google_calendar_id or appointment.google_calendar_id
            )

            if not google_event_id:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "The appointment does not have a Google Calendar event ID."
                    ),
                )

            appointment = repository.mark_calendar_synced(
                appointment=appointment,
                google_event_id=google_event_id,
                google_calendar_id=google_calendar_id,
            )

        else:
            appointment = repository.mark_calendar_synced(appointment=appointment)

    # Failed Google Calendar sync
    else:
        error_message = request.error or "Calendar synchronization failed."
        appointment = repository.mark_calendar_sync_failed(
            appointment=appointment,
            error_message=error_message,
        )
        notification_service = NotificationAutomationService(n8n_client=N8NClient())
        try:
            await notification_service.calendar_failed(
                appointment_id=(appointment.id),
                lead_id=(appointment.lead_id),
                error=error_message,
            )

        except N8NIntegrationError:
            pass

    # Response to n8n
    return {
        "ok": True,
        "appointment_id": appointment.id,
        "calendar_sync_status": appointment.calendar_sync_status.value,
        "google_event_id": appointment.google_event_id,
        "google_calendar_id": appointment.google_calendar_id,
    }


@router.post("/emails/{email_id}/send-result")
async def email_send_result(
    email_id: int,
    request: EmailSendResultRequest,
    db: Session = Depends(get_db),
    _: None = Depends(verify_n8n_secret),
):
    repository = OutboundEmailRepository(db)
    email = repository.get_by_id(email_id)
    if email is None:
        raise HTTPException(status_code=404, detail="Email not found.")
    if request.event_id != f"email:{email.id}:send:v1":
        raise HTTPException(status_code=400, detail="Invalid automation event ID.")
    if request.status == "sent" and not request.external_message_id:
        raise HTTPException(status_code=400, detail="external_message_id is required.")
    try:
        changed = repository.apply_delivery_result(
            email=email,
            status=request.status,
            external_message_id=request.external_message_id,
            error=request.error,
        )
    except EmailStateConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if changed:
        try:
            notification_service = NotificationAutomationService(n8n_client=N8NClient())
            if request.status == "sent":
                await notification_service.email_sent(
                    email_id=email.id, lead_id=email.lead_id
                )
            else:
                await notification_service.email_failed(
                    email_id=email.id,
                    lead_id=email.lead_id,
                    error=request.error or "Email sending failed.",
                )
        except (N8NIntegrationError, RuntimeError):
            # Delivery is committed even when optional notifications are unavailable.
            pass
    return {
        "ok": True,
        "email_id": email.id,
        "status": email.status.value,
        "external_message_id": email.external_message_id,
        "ignored": not changed,
    }


def follow_up_sender_name(
    db: Session,
    lead,
) -> str | None:
    """Who signs the draft: the assigned employee, else the lead creator's employee, else the configured name."""
    creator = db.get(UserModel, lead.created_by_user_id)
    for employee_id in (
        lead.assigned_employee_id,
        creator.employee_id if creator else None,
    ):
        employee = (
            db.get(EmployeeModel, employee_id) if employee_id is not None else None
        )
        if employee is not None and employee.is_active:
            return employee.name
    return os.getenv("FOLLOWUP_SENDER_NAME", "").strip() or None


@router.get("/follow-ups/due")
def get_due_follow_ups(
    limit: int = 100,
    db: Session = Depends(get_db),
    _: None = Depends(verify_n8n_secret),
):
    if limit < 1 or limit > 500:
        raise HTTPException(
            status_code=400,
            detail=("limit must be between 1 and 500."),
        )

    repository = LeadRepository(db)
    email_repository = OutboundEmailRepository(db)
    now = datetime.now(timezone.utc)

    items = []
    offset = 0
    # Already-prepared leads keep their due date, so read past them until the page is full.
    while len(items) < limit:
        leads = repository.list_due_follow_ups(
            now=now,
            limit=limit,
            offset=offset,
        )
        for lead in leads:
            if lead.next_follow_up_at is None:
                continue

            idempotency_key = build_follow_up_idempotency_key(
                lead_id=lead.id,
                next_follow_up_at=(lead.next_follow_up_at),
            )
            existing_email = email_repository.get_by_idempotency_key(idempotency_key)
            if existing_email is not None:
                continue

            items.append(
                {
                    "lead_id": lead.id,
                    "full_name": lead.full_name,
                    "company_name": (lead.company_name),
                    "status": (lead.status.value),
                    "sender_name": follow_up_sender_name(db, lead),
                    "last_contacted_at": (lead.last_contacted_at),
                    "next_follow_up_at": (lead.next_follow_up_at),
                }
            )
            if len(items) == limit:
                break

        if len(leads) < limit:
            break
        offset += limit

    return {
        "count": len(items),
        "items": items,
    }


@router.post("/follow-ups/{lead_id}/prepare")
def prepare_follow_up(
    lead_id: int,
    request: PrepareFollowUpRequest,
    db: Session = Depends(get_db),
    _: None = Depends(verify_n8n_secret),
):
    lead_repository = LeadRepository(db)
    lead = lead_repository.get_by_id(lead_id)
    if lead is None:
        raise HTTPException(
            status_code=404,
            detail="Lead not found.",
        )
    from app.config import automation_not_before

    cutoff = automation_not_before()
    if cutoff is not None and lead.created_at < cutoff:
        raise HTTPException(
            status_code=409,
            detail="Legacy lead is outside the configured automation scope.",
        )
    now = datetime.now(timezone.utc)

    if lead.next_follow_up_at is None:
        raise HTTPException(
            status_code=409,
            detail=("Lead does not have a scheduled follow-up."),
        )

    if lead.next_follow_up_at > now:
        raise HTTPException(
            status_code=409,
            detail=("Follow-up is not due yet."),
        )

    if lead is None:
        raise HTTPException(
            status_code=404,
            detail="Lead not found.",
        )

    if not lead.email:
        raise HTTPException(
            status_code=409,
            detail=("Lead does not have an email address."),
        )

    idempotency_key = build_follow_up_idempotency_key(
        lead_id=lead.id,
        next_follow_up_at=(lead.next_follow_up_at),
    )

    subject = request.subject.strip()
    body = request.body.strip()

    if not subject or not body:
        raise HTTPException(
            status_code=400,
            detail=("Subject and body are required."),
        )

    repository = OutboundEmailRepository(db)
    email, created = repository.create_pending_idempotent(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject=subject,
        body=body,
        created_by_user_id=lead.created_by_user_id,
        idempotency_key=(idempotency_key),
    )

    return {
        "created": created,
        "duplicate": (not created),
        "email_id": email.id,
        "lead_id": email.lead_id,
        "status": (email.status.value),
        "requires_approval": True,
        "idempotency_key": (email.idempotency_key),
    }


@router.post("/appointments/retry")
async def retry_calendar_appointments(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: None = Depends(verify_n8n_secret),
):
    appointment_repository = AppointmentRepository(db)
    lead_repository = LeadRepository(db)
    n8n_client = N8NClient()
    automation_service = AppointmentAutomationService(
        n8n_client=n8n_client,
        appointment_repository=appointment_repository,
        lead_repository=lead_repository,
    )
    retry_service = CalendarRetryService(
        appointment_repository=appointment_repository,
        automation_service=automation_service,
    )

    return await retry_service.retry_failed_appointments(
        limit=limit,
    )


from app.schemas.n8n import EmailClaimRequest


@router.post("/emails/{email_id}/claim-send")
def claim_email_send(
    email_id: int,
    request: EmailClaimRequest,
    db: Session = Depends(get_db),
    _: None = Depends(verify_n8n_secret),
):
    repository = OutboundEmailRepository(db)
    email = repository.get_by_id(email_id)
    if email is None:
        raise HTTPException(status_code=404, detail="Email not found.")
    if request.event_id != f"email:{email_id}:send:v1":
        raise HTTPException(status_code=400, detail="Invalid automation event ID.")
    claimed = repository.claim_provider_delivery(email=email)
    result = {"claimed": claimed, "event_id": request.event_id, "email_id": email_id}
    if claimed:
        # Use the reviewed database content, not arbitrary webhook body fields.
        result["email"] = {
            "id": email.id,
            "recipient_email": email.recipient_email,
            "subject": email.subject,
            "body": email.body,
        }
    return result


from app.schemas.n8n import CalendarClaimRequest


@router.post("/appointments/{appointment_id}/claim-sync")
def claim_calendar_sync(
    appointment_id: int,
    request: CalendarClaimRequest,
    db: Session = Depends(get_db),
    _: None = Depends(verify_n8n_secret),
):
    appointment = db.scalar(
        select(AppointmentModel)
        .where(AppointmentModel.id == appointment_id)
        .with_for_update()
    )
    match = re.fullmatch(
        rf"appointment:{appointment_id}:calendar-(create|update|cancel):v([1-9][0-9]*)",
        request.event_id,
    )
    if appointment is None:
        raise HTTPException(status_code=404, detail="Appointment not found.")
    if match is None:
        raise HTTPException(status_code=400, detail="Invalid calendar event ID.")
    if (
        appointment.automation_archived_at is not None
        or appointment.calendar_sync_status != CalendarSyncStatus.PENDING
        or appointment.calendar_sync_version != int(match.group(2))
        or appointment.calendar_sync_operation != match.group(1)
        or appointment.calendar_sync_version_attempts != request.sync_attempt
        or appointment.calendar_delivery_claimed_at is not None
    ):
        db.rollback()
        return {"claimed": False}
    lead = LeadRepository(db).get_by_id(appointment.lead_id)
    if lead is None:
        raise HTTPException(status_code=409, detail="Appointment lead unavailable.")
    event = {
        "event_id": request.event_id,
        "event_type": {
            "create": "appointment.created",
            "update": "appointment.updated",
            "cancel": "appointment.cancelled",
        }[match.group(1)],
        "sync_attempt": request.sync_attempt,
        "appointment": {
            "id": appointment.id,
            "lead_id": lead.id,
            "lead_name": lead.full_name,
            "employee_id": appointment.employee_id,
            "scheduled_start": appointment.scheduled_start.isoformat(),
            "scheduled_end": appointment.scheduled_end.isoformat(),
            "notes": appointment.notes,
            "google_event_id": appointment.google_event_id,
            "google_calendar_id": appointment.google_calendar_id,
        },
    }
    appointment.calendar_delivery_claimed_at = datetime.now(timezone.utc)
    db.commit()
    return {"claimed": True, "event": event}
