from datetime import (
    datetime,
    timezone,
)
from sqlalchemy.orm import Session
from app.models.outbound_email import (
    OutboundEmailModel,
    OutboundEmailStatus,
)
from sqlalchemy import func, or_, select, update
from datetime import timedelta
from app.models.lead import LeadModel
from app.services.follow_up_helpers import (
    build_follow_up_idempotency_key,
)

FOLLOW_UP_INTERVAL = timedelta(days=3)


class EmailStateConflict(ValueError):
    pass


from sqlalchemy.exc import (
    IntegrityError,
)


class OutboundEmailRepository:
    def __init__(
        self,
        db: Session,
    ):
        self.db = db

    def get_by_id(
        self,
        email_id: int,
    ) -> OutboundEmailModel | None:
        return self.db.get(
            OutboundEmailModel,
            email_id,
        )

    def list_page(
        self,
        *,
        status=None,
        include_archived=False,
        only_user_id=None,
        only_employee_id=None,
        limit=25,
        offset=0,
    ):
        """Newest first, as (email, lead name) rows plus the total. only_user_id limits it to that agent's leads."""
        conditions = []
        if status is not None:
            conditions.append(OutboundEmailModel.status == status)
        if not include_archived:
            conditions.append(OutboundEmailModel.automation_archived_at.is_(None))
        if only_user_id is not None:
            mine = LeadModel.created_by_user_id == only_user_id
            if only_employee_id is not None:
                mine = or_(mine, LeadModel.assigned_employee_id == only_employee_id)
            conditions.append(mine)
        rows = self.db.execute(
            select(OutboundEmailModel, LeadModel.full_name)
            .join(LeadModel, LeadModel.id == OutboundEmailModel.lead_id)
            .where(*conditions)
            .order_by(OutboundEmailModel.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        total = self.db.scalar(
            select(func.count())
            .select_from(OutboundEmailModel)
            .join(LeadModel, LeadModel.id == OutboundEmailModel.lead_id)
            .where(*conditions)
        )
        return rows, total

    def create_pending(
        self,
        *,
        lead_id: int,
        recipient_email: str,
        subject: str,
        body: str,
        created_by_user_id: int,
    ) -> OutboundEmailModel:
        email = OutboundEmailModel(
            lead_id=lead_id,
            recipient_email=recipient_email,
            subject=subject,
            body=body,
            status=(OutboundEmailStatus.PENDING_APPROVAL),
            created_by_user_id=(created_by_user_id),
        )

        self.db.add(email)
        self.db.commit()
        self.db.refresh(email)
        return email

    def _postpone_follow_up(self, *, email, now):
        # An undelivered draft still owns its due date, which would block the lead forever.
        # Skip leads whose date was changed after this draft was prepared.
        due = self.db.scalar(
            select(LeadModel.next_follow_up_at).where(LeadModel.id == email.lead_id)
        )
        if email.idempotency_key is None or due is None:
            return
        if email.idempotency_key != build_follow_up_idempotency_key(
            lead_id=email.lead_id, next_follow_up_at=due
        ):
            return
        self.db.execute(
            update(LeadModel)
            .where(LeadModel.id == email.lead_id, LeadModel.next_follow_up_at == due)
            .values(next_follow_up_at=now + FOLLOW_UP_INTERVAL)
            .execution_options(synchronize_session=False)
        )

    def _transition(
        self, email, expected, target, postpone_follow_up=False, seen=None, **values
    ):
        statement = (
            update(OutboundEmailModel)
            .where(
                *([OutboundEmailModel.updated_at == seen] if seen is not None else []),
                OutboundEmailModel.id == email.id,
                OutboundEmailModel.automation_archived_at.is_(None),
                OutboundEmailModel.status == expected,
            )
            .values(status=target, **values)
            .execution_options(synchronize_session=False)
        )
        try:
            changed = self.db.execute(statement).rowcount
            if changed != 1:
                raise EmailStateConflict("Email state changed; reload before retrying.")
            if postpone_follow_up:
                self._postpone_follow_up(email=email, now=datetime.now(timezone.utc))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(email)
        return email

    def edit_pending(self, *, email, subject, body):
        return self._transition(
            email,
            OutboundEmailStatus.PENDING_APPROVAL,
            OutboundEmailStatus.PENDING_APPROVAL,
            subject=subject,
            body=body,
            updated_at=datetime.now(timezone.utc),
        )

    def approve(self, *, email, approved_by_user_id, seen=None):
        return self._transition(
            email,
            OutboundEmailStatus.PENDING_APPROVAL,
            OutboundEmailStatus.APPROVED,
            seen=seen,
            approved_by_user_id=approved_by_user_id,
            approved_at=datetime.now(timezone.utc),
        )

    def mark_sending(self, *, email):
        return self._transition(
            email,
            OutboundEmailStatus.APPROVED,
            OutboundEmailStatus.SENDING,
            automation_error=None,
        )

    def claim_provider_delivery(self, *, email):
        # Durable, one-way claim: a replay or a worker restart cannot resend.
        try:
            changed = self.db.execute(
                update(OutboundEmailModel)
                .where(
                    OutboundEmailModel.id == email.id,
                    OutboundEmailModel.automation_archived_at.is_(None),
                    OutboundEmailModel.status == OutboundEmailStatus.SENDING,
                    OutboundEmailModel.delivery_claimed_at.is_(None),
                )
                .values(delivery_claimed_at=datetime.now(timezone.utc))
                .execution_options(synchronize_session=False)
            ).rowcount
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(email)
        return changed == 1

    def record_dispatch_uncertainty(self, *, email, error):
        # A timeout does not prove the external provider failed to send.
        self.db.execute(
            update(OutboundEmailModel)
            .where(
                OutboundEmailModel.id == email.id,
                OutboundEmailModel.automation_archived_at.is_(None),
                OutboundEmailModel.status == OutboundEmailStatus.SENDING,
            )
            .values(automation_error=error[:2000])
            .execution_options(synchronize_session=False)
        )
        self.db.commit()
        self.db.refresh(email)

    def apply_delivery_result(
        self, *, email, status, external_message_id=None, error=None
    ):
        now = datetime.now(timezone.utc)
        success = status == "sent"
        allowed = (
            [OutboundEmailStatus.SENDING, OutboundEmailStatus.FAILED]
            if success
            else [OutboundEmailStatus.SENDING]
        )
        values = dict(
            status=OutboundEmailStatus.SENT if success else OutboundEmailStatus.FAILED,
            automation_error=None
            if success
            else (error or "Email sending failed.")[:2000],
        )
        if success:
            values.update(external_message_id=external_message_id, sent_at=now)
        try:
            changed = self.db.execute(
                update(OutboundEmailModel)
                .where(
                    OutboundEmailModel.id == email.id,
                    OutboundEmailModel.automation_archived_at.is_(None),
                    OutboundEmailModel.status.in_(allowed),
                )
                .values(**values)
                .execution_options(synchronize_session=False)
            ).rowcount
            if changed and success:
                # Delivery and follow-up move together, or neither is committed.
                self.db.execute(
                    update(LeadModel)
                    .where(LeadModel.id == email.lead_id)
                    .values(
                        last_contacted_at=now,
                        next_follow_up_at=now + FOLLOW_UP_INTERVAL,
                    )
                )
            elif changed:
                self._postpone_follow_up(email=email, now=now)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(email)
        if not changed:
            if email.automation_archived_at is not None:
                return False
            if email.status not in {
                OutboundEmailStatus.SENT,
                OutboundEmailStatus.FAILED,
            }:
                raise EmailStateConflict("Email has not been dispatched.")
            if (
                success
                and email.status == OutboundEmailStatus.SENT
                and email.external_message_id != external_message_id
            ):
                raise EmailStateConflict("Conflicting delivery message ID.")
        return bool(changed)

    def mark_sent(self, *, email, external_message_id):
        self.apply_delivery_result(
            email=email, status="sent", external_message_id=external_message_id
        )
        return email

    def mark_failed(self, *, email, error_message):
        self.apply_delivery_result(email=email, status="failed", error=error_message)
        return email

    def reject(self, *, email):
        return self._transition(
            email,
            OutboundEmailStatus.PENDING_APPROVAL,
            OutboundEmailStatus.REJECTED,
            postpone_follow_up=True,
        )

    def get_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> OutboundEmailModel | None:
        statement = select(OutboundEmailModel).where(
            OutboundEmailModel.idempotency_key == idempotency_key
        )
        return self.db.scalar(statement)

    def create_pending_idempotent(
        self,
        *,
        lead_id: int,
        recipient_email: str,
        subject: str,
        body: str,
        created_by_user_id: int,
        idempotency_key: str,
    ) -> tuple[
        OutboundEmailModel,
        bool,
    ]:
        existing = self.get_by_idempotency_key(idempotency_key)
        if existing is not None:
            return (
                existing,
                False,
            )

        email = OutboundEmailModel(
            lead_id=lead_id,
            recipient_email=recipient_email,
            subject=subject,
            body=body,
            status=(OutboundEmailStatus.PENDING_APPROVAL),
            created_by_user_id=(created_by_user_id),
            idempotency_key=(idempotency_key),
        )
        self.db.add(email)

        try:
            self.db.commit()

        except IntegrityError:
            self.db.rollback()

            existing = self.get_by_idempotency_key(idempotency_key)
            if existing is not None:
                return (
                    existing,
                    False,
                )
            raise

        self.db.refresh(email)
        return (
            email,
            True,
        )
