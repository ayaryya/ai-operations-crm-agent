"""What needs attention today, limited to the records the user may open."""

from datetime import datetime, timedelta, timezone
from sqlalchemy import false, func, or_, select
from app.config import automation_not_before, end_of_today, start_of_today
from app.models.appointment import (
    AppointmentModel,
    AppointmentStatus,
    CalendarSyncStatus,
)
from app.models.employee import EmployeeModel
from app.models.lead import LeadModel, LeadStatus
from app.models.opportunity import OpportunityModel
from app.models.outbound_email import OutboundEmailModel, OutboundEmailStatus
from app.security.data_scope import get_opportunity_employee_scope
from app.models.user import UserModel, UserRole

OPEN_LEADS = (
    LeadStatus.NEW,
    LeadStatus.CONTACTED,
    LeadStatus.QUALIFIED,
)


def build_dashboard(
    db,
    user: UserModel,
) -> dict:
    everything = user.role in {
        UserRole.ADMIN,
        UserRole.SALES_MANAGER,
    }
    employee_id = user.employee_id
    # The same rules as the pages: agents see leads they created or were given, and their own appointments and deals.
    lead_scope = (
        []
        if everything
        else [
            or_(
                LeadModel.created_by_user_id == user.id,
                LeadModel.assigned_employee_id == employee_id
                if employee_id is not None
                else false(),
            )
        ]
    )

    def own(column):
        return (
            []
            if everything
            else [column == employee_id if employee_id is not None else false()]
        )

    now, today, tomorrow = datetime.now(timezone.utc), start_of_today(), end_of_today()

    def leads(*conditions) -> int:
        return db.scalar(
            select(func.count()).select_from(LeadModel).where(*lead_scope, *conditions)
        )

    def emails(*conditions) -> int:
        return db.scalar(
            select(func.count())
            .select_from(OutboundEmailModel)
            .join(LeadModel, LeadModel.id == OutboundEmailModel.lead_id)
            .where(
                *lead_scope,
                OutboundEmailModel.automation_archived_at.is_(None),
                *conditions,
            )
        )

    current = [
        *own(AppointmentModel.employee_id),
        AppointmentModel.automation_archived_at.is_(None),
    ]

    def appointments(*conditions) -> int:
        return db.scalar(
            select(func.count())
            .select_from(AppointmentModel)
            .where(*current, *conditions)
        )

    cutoff = automation_not_before()
    counts = {
        "pending_emails": emails(
            OutboundEmailModel.status == OutboundEmailStatus.PENDING_APPROVAL
        ),
        "appointments_to_close": appointments(
            AppointmentModel.status == AppointmentStatus.SCHEDULED,
            AppointmentModel.scheduled_end <= now,
        ),
        "due_follow_ups": leads(
            LeadModel.created_at >= cutoff if cutoff else True,
            LeadModel.next_follow_up_at < tomorrow,
            LeadModel.status.in_(OPEN_LEADS),
        ),
        "new_leads": leads(LeadModel.status == LeadStatus.NEW),
        "failed_emails": emails(
            OutboundEmailModel.status == OutboundEmailStatus.FAILED,
            OutboundEmailModel.updated_at >= now - timedelta(days=7),
        ),
        "calendar_problems": appointments(
            AppointmentModel.calendar_sync_status == CalendarSyncStatus.FAILED
        ),
    }
    if everything:
        counts["unassigned_leads"] = leads(
            LeadModel.status == LeadStatus.QUALIFIED,
            LeadModel.assigned_employee_id.is_(None),
        )

    rows = db.execute(
        select(AppointmentModel, LeadModel, EmployeeModel.name)
        .join(LeadModel, LeadModel.id == AppointmentModel.lead_id)
        .join(EmployeeModel, EmployeeModel.id == AppointmentModel.employee_id)
        .where(
            *current,
            AppointmentModel.status == AppointmentStatus.SCHEDULED,
            AppointmentModel.scheduled_end > today,
            AppointmentModel.scheduled_start < tomorrow,
        )
        .order_by(AppointmentModel.scheduled_start)
        .limit(50)
    ).all()

    def may_open(lead) -> bool:
        return (
            everything
            or lead.created_by_user_id == user.id
            or lead.assigned_employee_id == employee_id
        )

    scope = get_opportunity_employee_scope(user, db)
    deals = [] if scope is None else [OpportunityModel.employee_id.in_(scope)]
    month = today.date().replace(day=1)
    closed = {
        stage: (count, value)
        for stage, count, value in db.execute(
            select(
                OpportunityModel.deal_stage,
                func.count(),
                func.sum(OpportunityModel.close_value),
            )
            .where(
                *deals,
                OpportunityModel.close_date >= month,
                OpportunityModel.deal_stage.in_(
                    (
                        "Won",
                        "Lost",
                    )
                ),
            )
            .group_by(OpportunityModel.deal_stage)
        )
    }
    return {
        "counts": counts,
        "today": [
            {
                "id": item.id,
                "lead_name": lead.full_name if may_open(lead) else None,
                "employee_name": name,
                "scheduled_start": item.scheduled_start,
                "scheduled_end": item.scheduled_end,
            }
            for item, lead, name in rows
        ],
        "deals": {
            "open": db.scalar(
                select(func.count())
                .select_from(OpportunityModel)
                .where(
                    *deals,
                    OpportunityModel.deal_stage.in_(
                        (
                            "Prospecting",
                            "Engaging",
                        )
                    ),
                )
            ),
            "won_this_month": closed.get("Won", (0, 0))[0],
            "won_value_this_month": float(closed.get("Won", (0, 0))[1] or 0),
            "lost_this_month": closed.get("Lost", (0, 0))[0],
        },
    }
