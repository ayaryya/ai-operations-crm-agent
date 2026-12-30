from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session
from app.models.employee import EmployeeModel
from app.models.lead import (
    LeadModel,
    LeadSource,
    LeadStatus,
)
from app.models.outbound_email import (
    OutboundEmailModel,
    OutboundEmailStatus,
)
from datetime import datetime, timezone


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
        other_than: int | None = None,
    ) -> LeadModel | None:
        conditions = []

        if email is not None:
            conditions.append(LeadModel.email == email)

        if phone is not None:
            conditions.append(LeadModel.phone == phone)

        if not conditions:
            return None

        statement = select(LeadModel).where(or_(*conditions)).limit(1)
        if other_than is not None:
            statement = statement.where(LeadModel.id != other_than)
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

    def list_page(
        self,
        *,
        status: LeadStatus | None,
        search: str | None,
        only_user_id: int | None,
        only_employee_id: int | None,
        limit: int,
        offset: int,
        only: str | None = None,
        due_before: datetime | None = None,
        ids: list[int] | None = None,
        employee_ids: list[int] | None = None,
    ) -> tuple[list, int]:
        """Leads with the assigned employee's name, newest first, and how many match in total."""
        conditions = []
        if status is not None:
            conditions.append(LeadModel.status == status)
        if only == "unassigned":
            conditions += [
                LeadModel.status == LeadStatus.QUALIFIED,
                LeadModel.assigned_employee_id.is_(None),
            ]
        elif only == "no_employee":
            conditions.append(LeadModel.assigned_employee_id.is_(None))
        elif only == "due":
            from app.config import automation_not_before

            if (cutoff := automation_not_before()) is not None:
                conditions.append(LeadModel.created_at >= cutoff)
            conditions += [
                LeadModel.next_follow_up_at < due_before,
                LeadModel.status.in_(
                    [
                        LeadStatus.NEW,
                        LeadStatus.CONTACTED,
                        LeadStatus.QUALIFIED,
                    ]
                ),
            ]
        if ids is not None:
            conditions.append(LeadModel.id.in_(ids))
        if employee_ids is not None:
            conditions.append(LeadModel.assigned_employee_id.in_(employee_ids))
        if search:
            matches = [
                column.icontains(search, autoescape=True)
                for column in (
                    LeadModel.full_name,
                    LeadModel.company_name,
                    LeadModel.email,
                    LeadModel.phone,
                )
            ]
            if search.isdecimal() and len(search) < 10:
                matches.append(LeadModel.id == int(search))
            conditions.append(or_(*matches))
        if only_user_id is not None:
            mine = LeadModel.created_by_user_id == only_user_id
            if only_employee_id is not None:
                mine = or_(mine, LeadModel.assigned_employee_id == only_employee_id)
            conditions.append(mine)
        rows = self.db.execute(
            select(LeadModel, EmployeeModel.name)
            .outerjoin(
                EmployeeModel, EmployeeModel.id == LeadModel.assigned_employee_id
            )
            .where(*conditions)
            .order_by(LeadModel.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return rows, self.db.scalar(
            select(func.count()).select_from(LeadModel).where(*conditions)
        )

    def list_names(
        self,
        *,
        only_user_id: int | None,
        only_employee_id: int | None,
    ) -> list:
        """Every lead this user may open, with just enough to recognise it by name."""
        query = select(
            LeadModel.id, LeadModel.full_name, LeadModel.company_name, LeadModel.status
        ).order_by(LeadModel.id.desc())
        if only_user_id is not None:
            mine = LeadModel.created_by_user_id == only_user_id
            query = query.where(
                mine
                if only_employee_id is None
                else or_(mine, LeadModel.assigned_employee_id == only_employee_id)
            )
        return list(self.db.execute(query).all())

    def set_next_follow_up(
        self,
        lead: LeadModel,
        at: datetime | None,
    ) -> LeadModel:
        lead.next_follow_up_at = at
        self.db.commit()
        self.db.refresh(lead)
        return lead

    def has_waiting_drafts(
        self,
        lead_id: int,
    ) -> bool:
        return (
            self.db.scalar(
                select(OutboundEmailModel.id)
                .where(*self._waiting_drafts(lead_id))
                .limit(1)
            )
            is not None
        )

    @staticmethod
    def _waiting_drafts(
        lead_id: int,
    ) -> tuple:
        return (
            OutboundEmailModel.lead_id == lead_id,
            OutboundEmailModel.status == OutboundEmailStatus.PENDING_APPROVAL,
            OutboundEmailModel.automation_archived_at.is_(None),
        )

    def update_details(
        self,
        lead: LeadModel,
        values: dict,
    ) -> LeadModel:
        if "email" in values and values["email"] != lead.email:
            if values["email"] is None:
                lead.next_follow_up_at = None
            else:
                # A waiting draft must not go to the old address. The new timestamp makes approvers read it again.
                self.db.execute(
                    update(OutboundEmailModel)
                    .where(*self._waiting_drafts(lead.id))
                    .values(
                        recipient_email=values["email"],
                        updated_at=datetime.now(timezone.utc),
                    )
                    .execution_options(synchronize_session=False)
                )
        for key, value in values.items():
            setattr(lead, key, value)
        self.db.commit()
        self.db.refresh(lead)
        return lead

    def update_status(
        self,
        lead: LeadModel,
        status: LeadStatus,
    ) -> LeadModel:
        previous, lead.status = lead.status, status
        if status == LeadStatus.DISQUALIFIED:
            lead.next_follow_up_at = None
        # Reopening a disqualified lead is not a new contact.
        if status == LeadStatus.CONTACTED and previous == LeadStatus.NEW:
            lead.last_contacted_at = datetime.now(timezone.utc)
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
        offset: int = 0,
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
            .order_by(LeadModel.next_follow_up_at, LeadModel.id)
            .offset(offset)
            .limit(limit)
        )

        return list(self.db.scalars(statement).all())
