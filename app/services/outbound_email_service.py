from app.models.outbound_email import (
    OutboundEmailModel,
    OutboundEmailStatus,
)
from app.models.user import (
    UserModel,
    UserRole,
)
from app.repositories.lead_repository import (
    LeadRepository,
)
from app.repositories.outbound_email_repository import (
    OutboundEmailRepository,
)
from app.security.permissions import (
    Permission,
    has_permission,
)


class EmailValidationError(Exception):
    pass


class EmailNotFoundError(Exception):
    pass


class EmailPermissionDeniedError(Exception):
    pass


class EmailApprovalError(Exception):
    pass


class OutboundEmailService:
    def __init__(
        self,
        *,
        repository: OutboundEmailRepository,
        lead_repository: LeadRepository,
        current_user: UserModel,
    ):
        self.repository = repository
        self.lead_repository = lead_repository
        self.current_user = current_user

    def _can_access_lead(
        self,
        lead,
    ) -> bool:
        if self.current_user.role in {
            UserRole.ADMIN,
            UserRole.SALES_MANAGER,
        }:
            return True

        if self.current_user.role == UserRole.SALES_AGENT:
            assigned_to_user = (
                self.current_user.employee_id is not None
                and lead.assigned_employee_id == self.current_user.employee_id
            )
            return assigned_to_user or lead.created_by_user_id == self.current_user.id

        return False

    @staticmethod
    def _clean(
        subject: str,
        body: str,
    ) -> tuple[str, str]:
        subject = " ".join(subject.split())
        body = body.strip()

        if not subject:
            raise EmailValidationError("Email subject cannot be empty.")
        if not body:
            raise EmailValidationError("Email body cannot be empty.")
        return subject, body

    def edit_email(
        self,
        *,
        email_id: int,
        subject: str,
        body: str,
    ) -> OutboundEmailModel:
        """Change a draft that still waits for approval. The recipient never changes here."""
        if not has_permission(
            self.current_user,
            Permission.EMAIL_PREPARE,
        ):
            raise EmailPermissionDeniedError(
                "You do not have permission to edit emails."
            )
        email = self.repository.get_by_id(email_id)
        if email is None:
            raise EmailNotFoundError("Email not found.")
        if not self._can_manage_email(email):
            raise EmailPermissionDeniedError("You cannot edit this email.")
        subject, body = self._clean(subject, body)
        return self.repository.edit_pending(
            email=email,
            subject=subject,
            body=body,
        )

    def prepare_email(
        self,
        *,
        lead_id: int,
        subject: str,
        body: str,
    ) -> OutboundEmailModel:
        if not has_permission(
            self.current_user,
            Permission.EMAIL_PREPARE,
        ):
            raise EmailPermissionDeniedError(
                "You do not have permission to prepare emails."
            )

        lead = self.lead_repository.get_by_id(lead_id)
        if lead is None:
            raise EmailValidationError("Lead not found.")

        if not self._can_access_lead(lead):
            raise EmailPermissionDeniedError("You cannot email this lead.")

        if not lead.email:
            raise EmailValidationError("Lead does not have an email address.")

        subject, body = self._clean(subject, body)
        return self.repository.create_pending(
            lead_id=lead.id,
            recipient_email=(lead.email),
            subject=subject,
            body=body,
            created_by_user_id=(self.current_user.id),
        )

    def _can_manage_email(
        self,
        email: OutboundEmailModel,
    ) -> bool:
        lead = self.lead_repository.get_by_id(email.lead_id)
        if lead is None:
            return False

        return self._can_access_lead(lead)

    def list_emails(
        self,
        *,
        status: OutboundEmailStatus | None = None,
        include_archived: bool = False,
        limit: int = 25,
        offset: int = 0,
    ):
        # The same rule as _can_access_lead, applied in the query.
        scope = {}
        if self.current_user.role == UserRole.SALES_AGENT:
            scope = {
                "only_user_id": self.current_user.id,
                "only_employee_id": self.current_user.employee_id,
            }
        elif self.current_user.role not in {
            UserRole.ADMIN,
            UserRole.SALES_MANAGER,
        }:
            raise EmailPermissionDeniedError(
                "You do not have permission to view emails."
            )

        return self.repository.list_page(
            status=status,
            include_archived=include_archived,
            limit=limit,
            offset=offset,
            **scope,
        )

    def approve_email(
        self,
        *,
        email_id: int,
        seen_version: str | None = None,
    ) -> OutboundEmailModel:
        if not has_permission(
            self.current_user,
            Permission.EMAIL_APPROVE,
        ):
            raise EmailPermissionDeniedError(
                "You do not have permission to approve emails."
            )

        email = self.repository.get_by_id(email_id)
        if email is None:
            raise EmailNotFoundError("Email not found.")

        if not self._can_manage_email(email):
            raise EmailPermissionDeniedError("You cannot approve this email.")

        if email.status == OutboundEmailStatus.REJECTED:
            raise EmailApprovalError("Rejected emails cannot be approved.")

        if email.status != OutboundEmailStatus.PENDING_APPROVAL:
            raise EmailApprovalError("Only pending emails can be approved.")

        if seen_version is not None and seen_version != email.updated_at.isoformat():
            raise EmailApprovalError(
                "This draft was edited after you opened it. Read it again first."
            )

        return self.repository.approve(
            email=email,
            approved_by_user_id=(self.current_user.id),
            seen=email.updated_at,
        )

    def reject_email(
        self,
        *,
        email_id: int,
    ) -> OutboundEmailModel:
        if not has_permission(
            self.current_user,
            Permission.EMAIL_APPROVE,
        ):
            raise EmailPermissionDeniedError(
                "You do not have permission to reject emails."
            )

        email = self.repository.get_by_id(email_id)
        if email is None:
            raise EmailNotFoundError("Email not found.")

        if not self._can_manage_email(email):
            raise EmailPermissionDeniedError("You cannot reject this email.")

        if email.status != OutboundEmailStatus.PENDING_APPROVAL:
            raise EmailApprovalError("Only pending emails can be rejected.")

        return self.repository.reject(email=email)
