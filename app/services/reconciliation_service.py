"""Read-only inventory of unresolved provider operations; never replay or resolve them."""

from datetime import datetime, timezone
from sqlalchemy import select, func
from app.models.outbound_email import OutboundEmailModel, OutboundEmailStatus
from app.models.appointment import AppointmentModel, CalendarSyncStatus


def build_reconciliation_report(db, *, limit=50, offset=0, now=None):
    now = now or datetime.now(timezone.utc)
    emails = OutboundEmailModel
    appointments = AppointmentModel
    email_filter = emails.status.in_(
        [OutboundEmailStatus.SENDING, OutboundEmailStatus.FAILED]
    ) & emails.automation_archived_at.is_(None)
    calendar_filter = appointments.calendar_sync_status.in_(
        [CalendarSyncStatus.PENDING, CalendarSyncStatus.FAILED]
    ) & appointments.automation_archived_at.is_(None)
    email_count = db.scalar(
        select(func.count()).select_from(emails).where(email_filter)
    )
    calendar_count = db.scalar(
        select(func.count()).select_from(appointments).where(calendar_filter)
    )
    email_rows = db.execute(
        select(
            emails.id,
            emails.status,
            emails.updated_at,
            emails.external_message_id,
            emails.delivery_claimed_at,
        )
        .where(email_filter)
        .order_by(emails.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    email_items = [
        {
            "id": row["id"],
            "status": row["status"].value,
            "updated_at": row["updated_at"],
            "has_provider_message_id": bool(row["external_message_id"]),
            "delivery_claimed": row["delivery_claimed_at"] is not None,
            "required_action": "Verify provider delivery before any manual status change or resend.",
        }
        for row in email_rows
    ]
    calendar_rows = db.execute(
        select(
            appointments.id,
            appointments.status,
            appointments.scheduled_end,
            appointments.calendar_sync_status,
            appointments.calendar_sync_operation,
            appointments.google_event_id,
        )
        .where(calendar_filter)
        .order_by(appointments.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    calendar_items = []
    for row in calendar_rows:
        end = row["scheduled_end"]
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        reasons = []
        if row["calendar_sync_operation"] not in {"create", "update", "cancel"}:
            reasons.append("missing_sync_operation")
        if end < now:
            reasons.append("appointment_in_past")
        if not row["google_event_id"]:
            reasons.append("missing_provider_event_id")
        calendar_items.append(
            {
                "id": row["id"],
                "status": row["status"].value,
                "sync_status": row["calendar_sync_status"].value,
                "operation": row["calendar_sync_operation"],
                "review_reasons": reasons,
                "required_action": "Verify calendar and intended action before replay or status changes.",
            }
        )
    return {
        "generated_at": now,
        "read_only": True,
        "limit": limit,
        "offset": offset,
        "archived": {
            "emails": db.scalar(
                select(func.count())
                .select_from(emails)
                .where(emails.automation_archived_at.is_not(None))
            ),
            "calendar": db.scalar(
                select(func.count())
                .select_from(appointments)
                .where(appointments.automation_archived_at.is_not(None))
            ),
        },
        "emails": {"total": email_count, "items": email_items},
        "calendar": {"total": calendar_count, "items": calendar_items},
    }
