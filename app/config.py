import os
from urllib.parse import urlparse


def validate_runtime_config():
    environment = os.getenv("APP_ENV", "development")
    if environment not in {"development", "test", "local", "staging", "production"}:
        raise RuntimeError("Unknown APP_ENV")
    if os.getenv("APP_ENV", "development") not in {"local", "staging", "production"}:
        return
    for name in ("JWT_SECRET_KEY", "N8N_SHARED_SECRET"):
        value = os.getenv(name, "")
        if len(value) < 32 or any(
            marker in value.lower()
            for marker in ("change-me", "replace-", "your-secret")
        ):
            raise RuntimeError(
                f"{name} must be a non-placeholder secret of at least 32 characters."
            )
    for name in (
        "OLLAMA_BASE_URL",
        "N8N_APPOINTMENT_WEBHOOK_URL",
        "N8N_EMAIL_WEBHOOK_URL",
        "N8N_NOTIFICATION_WEBHOOK_URL",
    ):
        if (
            name == "N8N_NOTIFICATION_WEBHOOK_URL"
            and os.getenv("N8N_NOTIFICATIONS_ENABLED", "true").lower() == "false"
        ):
            continue
        parsed = urlparse(os.getenv(name, ""))
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise RuntimeError(f"{name} must be configured for production.")


def automation_not_before():
    from datetime import datetime, timezone

    value = os.getenv("AUTOMATION_RECORDS_NOT_BEFORE")
    if not value:
        return None
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise RuntimeError("AUTOMATION_RECORDS_NOT_BEFORE must include a timezone")
    return result.astimezone(timezone.utc)
