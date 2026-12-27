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
            return (
                lead.assigned_employee_id == self.current_user.employee_id
                or lead.created_by_user_id == self.current_user.id
            )

        return False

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

        subject = subject.strip()
        body = body.strip()

        if not subject:
            raise EmailValidationError("Email subject cannot be empty.")
        if not body:
            raise EmailValidationError("Email body cannot be empty.")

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

    def approve_email(
        self,
        *,
        email_id: int,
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

        return self.repository.approve(
            email=email,
            approved_by_user_id=(self.current_user.id),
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
