from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient
from app.main import app
from app.database import get_db
from app.security.auth_dependencies import get_current_user
from app.models.user import UserRole
from app.services.reconciliation_service import build_reconciliation_report


def test_report_flags_legacy_ambiguity_without_content_or_mutations():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as c:
        c.execute(
            text(
                "CREATE TABLE outbound_emails (id INTEGER, status TEXT, updated_at DATETIME, external_message_id TEXT, delivery_claimed_at DATETIME, body TEXT, automation_archived_at DATETIME)"
            )
        )
        c.execute(
            text(
                "INSERT INTO outbound_emails VALUES (5,'SENDING','2026-10-10 10:00:00',NULL,'2026-12-08 10:00:00','private message',NULL)"
            )
        )
        c.execute(
            text(
                "CREATE TABLE appointments (id INTEGER, status TEXT, scheduled_end DATETIME, calendar_sync_status TEXT, calendar_sync_operation TEXT, google_event_id TEXT, automation_archived_at DATETIME)"
            )
        )
        c.execute(
            text(
                "INSERT INTO appointments VALUES (8,'SCHEDULED','2026-10-14 11:00:00','PENDING',NULL,NULL,NULL)"
            )
        )
    with Session(engine) as db:
        db.execute(text("PRAGMA query_only=ON"))
        report = build_reconciliation_report(
            db, now=datetime(2026, 12, 8, tzinfo=timezone.utc)
        )
        assert report["emails"]["total"] == 1
        assert report["emails"]["items"][0]["delivery_claimed"] is True
        assert report["emails"]["items"][0]["has_provider_message_id"] is False
        assert set(report["calendar"]["items"][0]["review_reasons"]) == {
            "missing_sync_operation",
            "appointment_in_past",
            "missing_provider_event_id",
        }
        assert "private message" not in str(report)
        paged = build_reconciliation_report(db, offset=1, limit=1)
        assert paged["emails"]["total"] == 1 and paged["emails"]["items"] == []
    engine.dispose()


@pytest.mark.parametrize(
    "role", [UserRole.SALES_MANAGER, UserRole.SALES_AGENT, UserRole.EMPLOYEE]
)
def test_report_denies_non_administrators(role):
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role=role)
    app.dependency_overrides[get_db] = lambda: Mock()
    try:
        with TestClient(app) as client:
            assert client.get("/operations/reconciliation").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_report_requires_authentication():
    with TestClient(app) as client:
        assert client.get("/operations/reconciliation").status_code == 401


def test_admin_report_validates_pagination(monkeypatch):
    builder = Mock(return_value={"read_only": True})
    monkeypatch.setattr("app.routers.operations.build_reconciliation_report", builder)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        role=UserRole.ADMIN
    )
    app.dependency_overrides[get_db] = lambda: Mock()
    try:
        with TestClient(app) as client:
            assert client.get("/operations/reconciliation").status_code == 200
            assert client.get("/operations/reconciliation?limit=101").status_code == 422
            assert client.get("/operations/reconciliation?offset=-1").status_code == 422
        assert builder.call_count == 1
    finally:
        app.dependency_overrides.clear()
