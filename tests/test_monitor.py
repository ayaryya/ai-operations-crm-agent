import json
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from app.operations_monitor import check_once, read_state, write_state
from app.main import app
from app.security.auth_dependencies import get_current_user
from app.models.user import UserRole


def test_monitor_debounces_outage_logs_once_and_recovers_after_restart(tmp_path):
    state = {}
    for _ in range(2):
        state, events = check_once(
            state, checker=lambda url: (False, "connection_unavailable")
        )
        assert events == []
        assert all(s["status"] == "suspect" for s in state["services"].values())
    state, events = check_once(
        state, checker=lambda url: (False, "connection_unavailable")
    )
    assert len(events) == 3
    assert all(e["event"] == "service_down" for e in events)
    path = tmp_path / "status.json"
    write_state(path, state)
    restored = read_state(path)
    state, events = check_once(
        restored, checker=lambda url: (False, "connection_unavailable")
    )
    assert events == []
    state, events = check_once(state, checker=lambda url: (True, "http_200"))
    assert len(events) == 3
    assert all(e["event"] == "service_recovered" for e in events)
    state, events = check_once(state, checker=lambda url: (True, "http_200"))
    assert events == []
    assert all(s["consecutive_failures"] == 0 for s in state["services"].values())


def test_health_status_current_stale_and_missing(monkeypatch, tmp_path):
    path = tmp_path / "status.json"
    monkeypatch.setenv("MONITOR_STATE_PATH", str(path))
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        role=UserRole.ADMIN
    )
    try:
        with TestClient(app) as client:
            assert client.get("/operations/health-status").status_code == 503
            state, _ = check_once({}, checker=lambda url: (True, "http_200"))
            write_state(path, state)
            response = client.get("/operations/health-status")
            assert response.status_code == 200
            assert response.json()["monitor_status"] == "current"
            state["checked_at"] = (
                datetime.now(timezone.utc) - timedelta(minutes=4)
            ).isoformat()
            write_state(path, state)
            assert client.get("/operations/health-status").status_code == 503
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "role", [UserRole.SALES_MANAGER, UserRole.SALES_AGENT, UserRole.EMPLOYEE]
)
def test_monitor_status_is_admin_only(role):
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role=role)
    try:
        with TestClient(app) as client:
            assert client.get("/operations/health-status").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_monitor_status_requires_authentication():
    with TestClient(app) as client:
        assert client.get("/operations/health-status").status_code == 401


def test_backup_freshness_detects_failure_missing_and_expired_status(tmp_path):
    from app.operations_monitor import probe_backup

    path = tmp_path / "status.json"
    now = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)
    assert probe_backup(path, now=now) == (False, "backup_status_unavailable")
    record = {"last_run_status": "success", "last_success_at": now.isoformat()}
    path.write_text(json.dumps(record), encoding="utf-8-sig")
    assert probe_backup(path, now=now) == (True, "recent_verified_local_backup")
    assert probe_backup(path, now=now + timedelta(hours=37)) == (False, "backup_stale")
    record["last_run_status"] = "failed"
    path.write_text(json.dumps(record), encoding="utf-8-sig")
    assert probe_backup(path, now=now) == (False, "last_backup_failed")


@pytest.mark.parametrize(
    "n8n, expected",
    [
        (None, (True, "recent_verified_local_backup")),
        ({"status": "success"}, (True, "recent_verified_local_backup")),
        ({"status": "failed"}, (False, "n8n_backup_failed")),
    ],
)
def test_monitor_reports_failed_n8n_backup(tmp_path, n8n, expected):
    from app.operations_monitor import probe_backup

    record = {
        "last_run_status": "success",
        "last_success_at": datetime.now(timezone.utc).isoformat(),
    }
    if n8n is not None:
        record["n8n"] = n8n
    path = tmp_path / "status.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    assert probe_backup(path) == expected
