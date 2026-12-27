from datetime import (
    datetime,
    timezone,
)


def build_follow_up_idempotency_key(
    *,
    lead_id: int,
    next_follow_up_at: datetime,
) -> str:
    due_at = next_follow_up_at.astimezone(timezone.utc)
    timestamp = int(due_at.timestamp())
    return f"followup:{lead_id}:{timestamp}"
