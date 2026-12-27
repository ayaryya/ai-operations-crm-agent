MAX_SYNC_ATTEMPTS = 5

PENDING_TIMEOUT_MINUTES = 5


def get_retry_delay_minutes(attempts: int) -> int:
    return 2 ** max(0, attempts - 1)
