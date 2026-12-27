from app.integrations.n8n.client import (
    N8NClient,
)


class NotificationAutomationService:
    def __init__(
        self,
        *,
        n8n_client: N8NClient,
    ):
        self.n8n_client = n8n_client

    async def lead_assigned(
        self,
        *,
        lead_id: int,
        lead_name: str,
        employee_id: int,
        employee_name: str,
    ) -> None:
        await self.n8n_client.send_notification_event(
            event_type="lead.assigned",
            event_id=(f"lead:{lead_id}:assigned:{employee_id}"),
            data={
                "lead_id": lead_id,
                "lead_name": lead_name,
                "employee_id": employee_id,
                "employee_name": employee_name,
            },
        )

    async def appointment_created(
        self,
        *,
        appointment_id: int,
        lead_id: int,
        lead_name: str,
        employee_id: int,
        scheduled_start: str,
        scheduled_end: str,
    ) -> None:
        await self.n8n_client.send_notification_event(
            event_type="appointment.created",
            event_id=(f"appointment:{appointment_id}:notification-created:v1"),
            data={
                "appointment_id": appointment_id,
                "lead_id": lead_id,
                "lead_name": lead_name,
                "employee_id": employee_id,
                "scheduled_start": scheduled_start,
                "scheduled_end": scheduled_end,
            },
        )

    async def appointment_cancelled(
        self,
        *,
        appointment_id: int,
        lead_id: int,
    ) -> None:
        await self.n8n_client.send_notification_event(
            event_type="appointment.cancelled",
            event_id=(f"appointment:{appointment_id}:notification-cancelled:v1"),
            data={
                "appointment_id": appointment_id,
                "lead_id": lead_id,
            },
        )

    async def email_sent(
        self,
        *,
        email_id: int,
        lead_id: int,
    ) -> None:
        await self.n8n_client.send_notification_event(
            event_type="email.sent",
            event_id=(f"email:{email_id}:notification-sent:v1"),
            data={
                "email_id": email_id,
                "lead_id": lead_id,
            },
        )

    async def email_failed(
        self,
        *,
        email_id: int,
        lead_id: int,
        error: str,
    ) -> None:
        await self.n8n_client.send_notification_event(
            event_type="email.failed",
            event_id=(f"email:{email_id}:notification-failed:v1"),
            data={
                "email_id": email_id,
                "lead_id": lead_id,
                "error": error[:500],
            },
        )

    async def calendar_failed(
        self,
        *,
        appointment_id: int,
        lead_id: int,
        error: str,
    ) -> None:
        await self.n8n_client.send_notification_event(
            event_type="calendar.failed",
            event_id=(f"appointment:{appointment_id}:notification-calendar-failed:v1"),
            data={
                "appointment_id": appointment_id,
                "lead_id": lead_id,
                "error": error[:500],
            },
        )
