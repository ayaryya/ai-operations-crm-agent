from datetime import datetime, timezone
from app.models.appointment import CalendarSyncStatus
from app.repositories.appointment_repository import (
    AppointmentRepository,
)
from app.integrations.n8n.appointment_dispatch_service import (
    AppointmentAutomationService,
    CalendarDispatchSkipped,
)
from app.integrations.n8n.client import N8NIntegrationError


class CalendarRetryService:
    def __init__(
        self,
        *,
        appointment_repository: AppointmentRepository,
        automation_service: AppointmentAutomationService,
    ):
        self.appointment_repository = appointment_repository
        self.automation_service = automation_service

    async def retry_failed_appointments(
        self,
        *,
        limit: int = 100,
    ) -> dict:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")
        now = datetime.now(timezone.utc)
        exhausted_count = self.appointment_repository.mark_exhausted_pending_as_failed(
            now=now,
        )
        candidates = self.appointment_repository.list_retry_candidates(
            now=now,
            limit=limit,
        )
        snapshots = [
            (
                appointment.id,
                appointment.calendar_sync_version,
                appointment.calendar_sync_operation,
                appointment.calendar_sync_version_attempts,
            )
            for appointment in candidates
        ]
        results = {
            "total": len(snapshots),
            "submitted": 0,
            "failed": 0,
            "skipped": 0,
            "items": [],
            "exhausted_pending": exhausted_count,
        }

        for appointment_id, version, operation, attempts in snapshots:
            claimed = self.appointment_repository.try_claim_calendar_retry(
                appointment_id=appointment_id,
                expected_version=version,
                expected_operation=operation,
                expected_attempts=attempts,
            )

            if not claimed:
                results["skipped"] += 1
                continue

            retry_claim = (version, attempts + 1)
            try:
                if operation == "create":
                    await self.automation_service.dispatch(
                        appointment_id=appointment_id,
                        retry_claim=retry_claim,
                    )

                elif operation == "update":
                    await self.automation_service.dispatch_update(
                        appointment_id=appointment_id,
                        retry_claim=retry_claim,
                    )

                elif operation == "cancel":
                    await self.automation_service.dispatch_cancel(
                        appointment_id=appointment_id,
                        retry_claim=retry_claim,
                    )

                else:
                    results["skipped"] += 1
                    continue

                results["submitted"] += 1

                results["items"].append(
                    {
                        "appointment_id": appointment_id,
                        "operation": operation,
                        "version": version,
                        "status": "submitted",
                    }
                )

            except CalendarDispatchSkipped:
                results["skipped"] += 1

            except N8NIntegrationError:
                results["failed"] += 1
                results["items"].append(
                    {
                        "appointment_id": appointment_id,
                        "operation": operation,
                        "version": version,
                        "status": "failed",
                    }
                )

        return results
