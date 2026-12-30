"""Local health polling with durable status and transition-only JSON logs.
No provider actions, messages or automatic service restarts are performed.
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen
from urllib.error import HTTPError, URLError


def configured_targets():
    import json
    from urllib.parse import urlparse

    targets = json.loads(os.environ["MONITOR_TARGETS_JSON"])
    if not isinstance(targets, dict) or not targets:
        raise ValueError("MONITOR_TARGETS_JSON must contain named health URLs")
    for name, url in targets.items():
        if urlparse(url).scheme not in {"http", "https"}:
            raise ValueError("Monitor URLs must use HTTP or HTTPS")
    return targets


def probe(url):
    try:
        with urlopen(url, timeout=3) as response:
            code = response.status
        return code == 200, f"http_{code}"
    except HTTPError as exc:
        return False, f"http_{exc.code}"
    except (URLError, OSError, TimeoutError):
        return False, "connection_unavailable"


def probe_backup(path, *, now=None):
    try:
        record = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if record.get("last_run_status") != "success":
            return False, "last_backup_failed"
        saved = datetime.fromisoformat(record["last_success_at"])
        age = ((now or datetime.now(timezone.utc)) - saved).total_seconds()
        if not 0 <= age <= 36 * 60 * 60:
            return False, "backup_stale"
        if record.get("n8n", {}).get("status", "success") != "success":
            return False, "n8n_backup_failed"
        if "offsite" in record:
            if record["offsite"].get("status") != "success":
                return False, "offsite_backup_failed"
            uploaded = record["offsite"].get("last_uploaded_at")
            # One missed evening is tolerated; after that the copies are not really off this computer.
            if not uploaded or (
                now or datetime.now(timezone.utc)
            ) - datetime.fromisoformat(uploaded) > timedelta(hours=60):
                return False, "offsite_not_uploaded"
        return True, "recent_verified_local_backup"
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False, "backup_status_unavailable"


def advance(previous, ok, detail, checked_at, threshold=3):
    failures = 0 if ok else min(previous.get("consecutive_failures", 0) + 1, threshold)
    state = "healthy" if ok else ("down" if failures >= threshold else "suspect")
    old = previous.get("status", "unknown")
    event = None
    if state == "down" and old != "down":
        event = "service_down"
    elif state == "healthy" and old == "down":
        event = "service_recovered"
    return {
        "status": state,
        "consecutive_failures": failures,
        "detail": detail,
        "checked_at": checked_at,
        "last_transition_at": checked_at
        if old != state
        else previous.get("last_transition_at", checked_at),
    }, event


def check_once(previous, *, checker=probe, now=None):
    timestamp = (now or datetime.now(timezone.utc)).isoformat()
    services, events = {}, []
    results = {name: checker(url) for name, url in configured_targets().items()}
    backup_path = os.getenv("BACKUP_STATUS_PATH")
    if backup_path:
        results["local_backup"] = probe_backup(backup_path, now=now)
    for name, (ok, detail) in results.items():
        service, event = advance(
            previous.get("services", {}).get(name, {}), ok, detail, timestamp
        )
        services[name] = service
        if event:
            events.append(
                {
                    "event": event,
                    "service": name,
                    "timestamp": timestamp,
                    "detail": detail,
                }
            )
    return {"checked_at": timestamp, "services": services}, events


def read_state(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(value, dict) and isinstance(value.get("services"), dict):
            return value
    except (OSError, ValueError):
        pass
    return {}


def write_state(path, state):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    temporary.replace(path)


def main():
    path = Path(os.getenv("MONITOR_STATE_PATH", "/monitor-state/status.json"))
    interval = int(os.getenv("MONITOR_INTERVAL_SECONDS", "30"))
    if not 5 <= interval <= 60:
        raise ValueError("Monitor interval must be between 5 and 60 seconds")
    previous = read_state(path)
    print(
        json.dumps({"event": "monitor_started", "interval_seconds": interval}),
        flush=True,
    )
    while True:
        current, events = check_once(previous)
        write_state(path, current)
        for event in events:
            print(json.dumps(event), flush=True)
        previous = current
        time.sleep(interval)


if __name__ == "__main__":
    main()
