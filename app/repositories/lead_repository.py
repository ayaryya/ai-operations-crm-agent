from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from app.models.lead import (
    LeadModel,
    LeadSource,
    LeadStatus,
)
from datetime import datetime


class LeadRepository:
    def __init__(
        self,
        db: Session,
    ):
        self.db = db

    def get_by_id(
        self,
        lead_id: int,
    ) -> LeadModel | None:
        statement = select(LeadModel).where(LeadModel.id == lead_id)
        return self.db.scalar(statement)

    def find_duplicate(
        self,
        *,
        email: str | None = None,
        phone: str | None = None,
    ) -> LeadModel | None:
        conditions = []

        if email is not None:
            conditions.append(LeadModel.email == email)

        if phone is not None:
            conditions.append(LeadModel.phone == phone)

        if not conditions:
            return None

        statement = select(LeadModel).where(or_(*conditions)).limit(1)
        return self.db.scalar(statement)

    def create(
        self,
        *,
        full_name: str,
        email: str | None,
        phone: str | None,
        company_name: str | None,
        source: LeadSource,
        status: LeadStatus,
        assigned_employee_id: int | None,
        created_by_user_id: int,
        notes: str | None,
    ) -> LeadModel:
        lead = LeadModel(
            full_name=full_name,
            email=email,
            phone=phone,
            company_name=company_name,
            source=source,
            status=status,
            assigned_employee_id=assigned_employee_id,
            created_by_user_id=created_by_user_id,
            notes=notes,
        )
        self.db.add(lead)
        self.db.commit()
        self.db.refresh(lead)
        return lead

    def update_status(
        self,
        lead: LeadModel,
        status: LeadStatus,
    ) -> LeadModel:
        lead.status = status
        self.db.commit()
        self.db.refresh(lead)
        return lead

    def assign_employee(
        self,
        lead: LeadModel,
        employee_id: int,
    ) -> LeadModel:
        lead.assigned_employee_id = employee_id
        self.db.commit()
        self.db.refresh(lead)
        return lead

    # نحسب كل موظف عليه كام Lead مفتوحة
    def count_active_assignments(
        self,
        employee_ids: set[int],
    ) -> dict[int, int]:
        if not employee_ids:
            return {}

        statement = (
            select(
                LeadModel.assigned_employee_id,
                func.count(LeadModel.id),
            )
            .where(
                LeadModel.assigned_employee_id.in_(employee_ids),
                LeadModel.status.notin_(
                    [
                        LeadStatus.DISQUALIFIED,
                        LeadStatus.CONVERTED,
                    ]
                ),
            )
            .group_by(LeadModel.assigned_employee_id)
        )

        rows = self.db.execute(statement).all()
        counts = {employee_id: 0 for employee_id in employee_ids}

        for employee_id, count in rows:
            counts[employee_id] = count

        return counts

    def get_by_id_for_update(
        self,
        lead_id: int,
    ) -> LeadModel | None:
        statement = select(LeadModel).where(LeadModel.id == lead_id).with_for_update()
        return self.db.scalar(statement)

    def mark_converted(
        self,
        *,
        lead: LeadModel,
        opportunity_id: int,
    ) -> LeadModel:
        lead.status = LeadStatus.CONVERTED
        lead.converted_opportunity_id = opportunity_id
        self.db.flush()
        return lead

    def update_follow_up_schedule(
        self,
        *,
        lead: LeadModel,
        last_contacted_at: datetime,
        next_follow_up_at: datetime | None,
    ) -> LeadModel:
        lead.last_contacted_at = last_contacted_at
        lead.next_follow_up_at = next_follow_up_at
        self.db.commit()
        self.db.refresh(lead)
        return lead

    def list_due_follow_ups(
        self,
        *,
        now: datetime,
        limit: int = 100,
    ) -> list[LeadModel]:
        from app.config import automation_not_before

        cutoff = automation_not_before()
        scope = [] if cutoff is None else [LeadModel.created_at >= cutoff]
        statement = (
            select(LeadModel)
            .where(
                *scope,
                LeadModel.next_follow_up_at.is_not(None),
                LeadModel.next_follow_up_at <= now,
                LeadModel.email.is_not(None),
                LeadModel.status.in_(
                    [
                        LeadStatus.NEW,
                        LeadStatus.CONTACTED,
                        LeadStatus.QUALIFIED,
                    ]
                ),
            )
            .order_by(LeadModel.next_follow_up_at)
            .limit(limit)
        )

        return list(self.db.scalars(statement).all())
