from app.integrations.n8n.client import (
    N8NClient,
    N8NIntegrationError,
)
from app.models.outbound_email import (
    OutboundEmailStatus,
)
from app.repositories.outbound_email_repository import (
    OutboundEmailRepository,
    EmailStateConflict,
)


class EmailAutomationService:
    def __init__(
        self,
        *,
        n8n_client: N8NClient,
        repository: OutboundEmailRepository,
    ):
        self.n8n_client = n8n_client
        self.repository = repository

    async def dispatch(
        self,
        *,
        email_id: int,
    ):
        email = self.repository.get_by_id(email_id)
        if email is None:
            raise N8NIntegrationError("Email not found.")

        if email.status != OutboundEmailStatus.APPROVED:
            raise N8NIntegrationError("Email must be approved before sending.")

        # Mark sending before contacting n8n. Helps prevent repeated sends.
        try:
            email = self.repository.mark_sending(email=email)
        except EmailStateConflict as exc:
            raise N8NIntegrationError(str(exc)) from exc
        try:
            await self.n8n_client.send_email_requested(
                email_id=email.id,
                lead_id=email.lead_id,
                recipient_email=(email.recipient_email),
                subject=email.subject,
                body=email.body,
            )

        except N8NIntegrationError as exc:
            self.repository.record_dispatch_uncertainty(email=email, error=str(exc))

            raise

        return email
