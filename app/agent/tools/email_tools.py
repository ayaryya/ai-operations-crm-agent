from app.services.outbound_email_service import (
    OutboundEmailService,
)


def prepare_lead_email(
    service: OutboundEmailService,
    lead_id: int,
    subject: str,
    body: str,
) -> dict:
    email = service.prepare_email(
        lead_id=lead_id,
        subject=subject,
        body=body,
    )
    return {
        "email_id": email.id,
        "lead_id": email.lead_id,
        "recipient_email": (email.recipient_email),
        "subject": email.subject,
        "body": email.body,
        "status": email.status.value,
        "requires_approval": True,
    }
