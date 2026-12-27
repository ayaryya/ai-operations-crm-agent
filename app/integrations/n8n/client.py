import os
import httpx


class N8NIntegrationError(Exception):
    pass


class N8NClient:
    def __init__(self):
        self.appointment_webhook_url = os.getenv("N8N_APPOINTMENT_WEBHOOK_URL")
        self.shared_secret = os.getenv("N8N_SHARED_SECRET")
        if not self.appointment_webhook_url:
            raise RuntimeError("N8N_APPOINTMENT_WEBHOOK_URL is not configured.")
        if not self.shared_secret:
            raise RuntimeError("N8N_SHARED_SECRET is not configured.")
        self.email_webhook_url = os.getenv("N8N_EMAIL_WEBHOOK_URL")
        self.notification_webhook_url = os.getenv("N8N_NOTIFICATION_WEBHOOK_URL")

    async def send_appointment_created(
        self,
        *,
        appointment_id: int,
        lead_id: int,
        lead_name: str,
        employee_id: int,
        scheduled_start: str,
        scheduled_end: str,
        notes: str | None,
        sync_version: int,
        sync_attempt: int,
    ) -> None:
        payload = {
            "event_type": ("appointment.created"),
            "event_id": (
                f"appointment:{appointment_id}:calendar-create:v{sync_version}"
            ),
            "sync_attempt": sync_attempt,
            "appointment": {
                "id": appointment_id,
                "lead_id": lead_id,
                "lead_name": lead_name,
                "employee_id": employee_id,
                "scheduled_start": (scheduled_start),
                "scheduled_end": (scheduled_end),
                "notes": notes,
            },
        }

        headers = {"X-Internal-Secret": (self.shared_secret)}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    self.appointment_webhook_url,
                    json=payload,
                    headers=headers,
                )

        except httpx.RequestError as exc:
            raise N8NIntegrationError("Could not reach n8n.") from exc

        if response.status_code not in {
            200,
            201,
            202,
        }:
            raise N8NIntegrationError(
                f"n8n rejected the appointment workflow. status={response.status_code}"
            )

    async def send_appointment_event(
        self,
        *,
        event_type: str,
        event_id: str,
        appointment: dict,
        sync_attempt: int,
    ) -> None:
        payload = {
            "event_type": event_type,
            "event_id": event_id,
            "appointment": appointment,
            "sync_attempt": sync_attempt,
        }
        headers = {"X-Internal-Secret": (self.shared_secret)}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    self.appointment_webhook_url,
                    json=payload,
                    headers=headers,
                )

        except httpx.RequestError as exc:
            raise N8NIntegrationError("Could not reach n8n.") from exc

        if response.status_code not in {
            200,
            201,
            202,
        }:
            raise N8NIntegrationError("n8n rejected the appointment workflow.")

    async def send_appointment_updated(
        self,
        *,
        appointment_id: int,
        lead_id: int,
        lead_name: str,
        employee_id: int,
        google_event_id: str | None,
        scheduled_start: str,
        sync_version: int,
        sync_attempt: int,
        scheduled_end: str,
        notes: str | None,
        google_calendar_id: str | None = None,
    ) -> None:

        await self.send_appointment_event(
            event_type="appointment.updated",
            sync_attempt=sync_attempt,
            event_id=f"appointment:{appointment_id}:calendar-update:v{sync_version}",
            appointment={
                "id": appointment_id,
                "lead_id": lead_id,
                "lead_name": lead_name,
                "employee_id": employee_id,
                "google_event_id": google_event_id,
                "google_calendar_id": google_calendar_id,
                "scheduled_start": scheduled_start,
                "scheduled_end": scheduled_end,
                "notes": notes,
            },
        )

    async def send_appointment_cancelled(
        self,
        *,
        appointment_id: int,
        google_event_id: str | None,
        sync_version: int,
        google_calendar_id: str | None = None,
        sync_attempt: int,
    ) -> None:
        await self.send_appointment_event(
            event_type="appointment.cancelled",
            sync_attempt=sync_attempt,
            event_id=(f"appointment:{appointment_id}:calendar-cancel:v{sync_version}"),
            appointment={
                "id": appointment_id,
                "google_event_id": google_event_id,
                "google_calendar_id": google_calendar_id,
            },
        )

    async def send_email_requested(
        self,
        *,
        email_id: int,
        lead_id: int,
        recipient_email: str,
        subject: str,
        body: str,
    ) -> None:
        if not self.email_webhook_url:
            raise N8NIntegrationError("N8N_EMAIL_WEBHOOK_URL is not configured.")

        payload = {
            "event_type": "email.send_requested",
            "event_id": (f"email:{email_id}:send:v1"),
            "email": {
                "id": email_id,
                "lead_id": lead_id,
                "recipient_email": recipient_email,
                "subject": subject,
                "body": body,
            },
        }
        headers = {"X-Internal-Secret": (self.shared_secret)}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    self.email_webhook_url,
                    json=payload,
                    headers=headers,
                )

        except httpx.RequestError as exc:
            raise N8NIntegrationError("Could not reach n8n email workflow.") from exc

        if response.status_code not in {
            200,
            201,
            202,
        }:
            raise N8NIntegrationError("n8n rejected the email workflow.")

    async def send_notification_event(
        self,
        *,
        event_type: str,
        event_id: str,
        data: dict,
    ) -> None:
        if os.getenv("N8N_NOTIFICATIONS_ENABLED", "true").lower() == "false":
            return
        if not self.notification_webhook_url:
            raise N8NIntegrationError("N8N_NOTIFICATION_WEBHOOK_URL is not configured.")

        payload = {
            "event_type": event_type,
            "event_id": event_id,
            "data": data,
        }
        headers = {"X-Internal-Secret": (self.shared_secret)}

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    self.notification_webhook_url,
                    json=payload,
                    headers=headers,
                )

        except httpx.RequestError as exc:
            raise N8NIntegrationError(
                "Could not reach n8n notification workflow."
            ) from exc

        if response.status_code not in {
            200,
            201,
            202,
        }:
            raise N8NIntegrationError(
                f"n8n rejected the notification. status={response.status_code}"
            )
