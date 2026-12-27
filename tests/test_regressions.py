import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient
from app.main import app
from app.models.outbound_email import OutboundEmailModel, OutboundEmailStatus as Status
from app.models.lead import LeadModel
from app.models.user import UserRole
from app.repositories.outbound_email_repository import (
    OutboundEmailRepository,
    EmailStateConflict,
)
from app.services.appointment_service import AppointmentService
from app.routers.appointments import get_appointment_service
from app.integrations.n8n.appointment_dispatch_service import (
    AppointmentAutomationService,
    CalendarDispatchSkipped,
)
from app.integrations.n8n.email_dispatch_service import EmailAutomationService
from app.integrations.n8n.client import N8NIntegrationError


@pytest.fixture
def email_db(tmp_path):
    engine = create_engine("sqlite+pysqlite:///" + (tmp_path / "test.db").as_posix())
    LeadModel.__table__.create(engine)
    OutboundEmailModel.__table__.create(engine)
    with Session(engine, expire_on_commit=False) as db:
        lead = LeadModel(
            full_name="Test", email="test@example.com", created_by_user_id=1
        )
        db.add(lead)
        db.flush()
        email = OutboundEmailModel(
            lead_id=lead.id,
            recipient_email=lead.email,
            subject="Test",
            body="Test",
            created_by_user_id=1,
            status=Status.PENDING_APPROVAL,
        )
        db.add(email)
        db.commit()
        yield db, OutboundEmailRepository(db), email, lead
    engine.dispose()


def test_all_python_files_parse():
    for path in (Path(__file__).resolve().parents[1] / "app").rglob("*.py"):
        ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def test_app_loads_and_health_works():
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/appointments").status_code == 401


def test_appointment_dependency_constructs_service():
    service = get_appointment_service(db=Mock(), current_user=Mock())
    assert isinstance(service, AppointmentService)
    assert service.repository is not None


def test_appointment_list_uses_initialized_repository():
    repository = Mock()
    repository.list_appointments.return_value = []
    service = AppointmentService(
        repository, Mock(), SimpleNamespace(role=UserRole.ADMIN)
    )
    assert service.list_appointments() == []
    repository.list_appointments.assert_called_once()


@pytest.mark.parametrize("method", ["dispatch", "dispatch_update", "dispatch_cancel"])
@pytest.mark.parametrize("retry", [False, True])
def test_calendar_dispatch_preserves_appointment(method, retry):
    from app.models.appointment import CalendarSyncStatus

    operation = {
        "dispatch": "create",
        "dispatch_update": "update",
        "dispatch_cancel": "cancel",
    }[method]
    appointment = SimpleNamespace(
        id=1,
        lead_id=1,
        employee_id=1,
        calendar_sync_version=2,
        calendar_sync_version_attempts=1,
        calendar_sync_operation=operation,
        calendar_sync_status=CalendarSyncStatus.PENDING,
        scheduled_start=Mock(),
        scheduled_end=Mock(),
        notes=None,
        google_event_id="event",
        google_calendar_id="calendar",
    )
    repository = Mock()
    repository.get_by_id.return_value = appointment
    leads = Mock()
    leads.get_by_id.return_value = SimpleNamespace(id=1, full_name="Test")
    client = SimpleNamespace(
        send_appointment_created=AsyncMock(),
        send_appointment_updated=AsyncMock(),
        send_appointment_cancelled=AsyncMock(),
    )
    service = AppointmentAutomationService(
        n8n_client=client, appointment_repository=repository, lead_repository=leads
    )
    result = asyncio.run(
        getattr(service, method)(
            appointment_id=1, retry_claim=(2, 1) if retry else None
        )
    )
    assert result is appointment
    assert sum(x.await_count for x in vars(client).values()) == 1


def test_stale_calendar_retry_is_not_dispatched():
    from app.models.appointment import CalendarSyncStatus

    appointment = SimpleNamespace(
        calendar_sync_version=3,
        calendar_sync_version_attempts=1,
        calendar_sync_operation="create",
        calendar_sync_status=CalendarSyncStatus.PENDING,
    )
    service = AppointmentAutomationService(
        n8n_client=Mock(), appointment_repository=Mock(), lead_repository=Mock()
    )
    with pytest.raises(CalendarDispatchSkipped):
        service._prepare_dispatch(
            appointment=appointment, operation="create", retry_claim=(2, 1)
        )


def test_stale_approval_and_duplicate_dispatch_are_rejected(email_db):
    db, repo, email, lead = email_db
    with Session(db.bind, expire_on_commit=False) as other:
        other_repo = OutboundEmailRepository(other)
        stale = other_repo.get_by_id(email.id)
        repo.approve(email=email, approved_by_user_id=1)
        with pytest.raises(EmailStateConflict):
            other_repo.approve(email=stale, approved_by_user_id=1)
        repo.mark_sending(email=email)
        with pytest.raises(EmailStateConflict):
            other_repo.mark_sending(email=stale)
    assert email.status == Status.SENDING


def start_sending(repo, email):
    repo.approve(email=email, approved_by_user_id=1)
    repo.mark_sending(email=email)


def test_delivery_callbacks_are_idempotent(email_db):
    db, repo, email, lead = email_db
    start_sending(repo, email)
    assert repo.apply_delivery_result(
        email=email, status="sent", external_message_id="msg1"
    )
    db.refresh(lead)
    due = lead.next_follow_up_at
    sent = email.sent_at
    assert not repo.apply_delivery_result(
        email=email, status="sent", external_message_id="msg1"
    )
    assert not repo.apply_delivery_result(
        email=email, status="failed", error="late failure"
    )
    db.refresh(lead)
    assert email.status == Status.SENT
    assert email.sent_at == sent
    assert lead.next_follow_up_at == due
    with pytest.raises(EmailStateConflict):
        repo.apply_delivery_result(
            email=email, status="sent", external_message_id="different"
        )


def test_callback_cannot_send_unapproved_email(email_db):
    _, repo, email, _ = email_db
    with pytest.raises(EmailStateConflict):
        repo.apply_delivery_result(
            email=email, status="sent", external_message_id="msg"
        )
    assert email.status == Status.PENDING_APPROVAL


def test_success_can_reconcile_previous_failure(email_db):
    _, repo, email, _ = email_db
    start_sending(repo, email)
    assert repo.apply_delivery_result(email=email, status="failed")
    assert repo.apply_delivery_result(
        email=email, status="sent", external_message_id="msg"
    )
    assert email.status == Status.SENT


def test_timeout_does_not_allow_resending(email_db):
    _, repo, email, _ = email_db
    repo.approve(email=email, approved_by_user_id=1)
    client = SimpleNamespace(
        send_email_requested=AsyncMock(side_effect=N8NIntegrationError("timeout"))
    )
    service = EmailAutomationService(n8n_client=client, repository=repo)
    with pytest.raises(N8NIntegrationError):
        asyncio.run(service.dispatch(email_id=email.id))
    assert email.status == Status.SENDING
    with pytest.raises(N8NIntegrationError):
        asyncio.run(service.dispatch(email_id=email.id))
    assert client.send_email_requested.await_count == 1


def test_delivery_and_follow_up_rollback_together(email_db, monkeypatch):
    db, repo, email, lead = email_db
    start_sending(repo, email)
    execute = db.execute

    def fail_follow_up(statement, *args, **kwargs):
        if getattr(getattr(statement, "table", None), "name", None) == "leads":
            raise RuntimeError("simulated database failure")
        return execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, "execute", fail_follow_up)
    with pytest.raises(RuntimeError):
        repo.apply_delivery_result(
            email=email, status="sent", external_message_id="msg"
        )
    db.refresh(email)
    db.refresh(lead)
    assert email.status == Status.SENDING
    assert lead.next_follow_up_at is None


@pytest.mark.parametrize(
    "method",
    [
        "update_appointment",
        "cancel_appointment",
        "complete_appointment",
        "mark_no_show",
    ],
)
def test_appointment_actions_use_initialized_repository(method):
    from datetime import datetime, timedelta, timezone
    from app.models.appointment import AppointmentStatus, CalendarSyncStatus

    now = datetime.now(timezone.utc)
    appointment = SimpleNamespace(
        id=1,
        employee_id=1,
        status=AppointmentStatus.SCHEDULED,
        calendar_sync_status=CalendarSyncStatus.SYNCED,
        google_event_id="event",
        scheduled_end=now - timedelta(hours=1),
    )
    repository = Mock()
    repository.get_by_id_for_update.return_value = appointment
    repository.find_conflict.return_value = None
    service = AppointmentService(
        repository, Mock(), SimpleNamespace(role=UserRole.ADMIN, id=1)
    )
    kwargs = {"appointment_id": 1}
    if method == "update_appointment":
        kwargs.update(
            scheduled_start=now + timedelta(days=1),
            scheduled_end=now + timedelta(days=1, hours=1),
        )
    getattr(service, method)(**kwargs)
    repository.get_by_id_for_update.assert_called_once_with(1)


def test_parallel_send_claim_has_one_winner(email_db):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    db, repo, email, _ = email_db
    repo.approve(email=email, approved_by_user_id=1)
    barrier = Barrier(2)

    def claim():
        with Session(db.bind) as session:
            repository = OutboundEmailRepository(session)
            item = repository.get_by_id(email.id)
            barrier.wait(timeout=5)
            try:
                repository.mark_sending(email=item)
                return True
            except EmailStateConflict:
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: claim(), range(2)))
    assert sorted(results) == [False, True]


def test_email_callback_notifies_only_once(email_db, monkeypatch):
    import app.routers.n8n_integrations as routes
    from app.schemas.n8n import EmailSendResultRequest

    db, repo, email, _ = email_db
    start_sending(repo, email)
    notifications = SimpleNamespace(email_sent=AsyncMock(), email_failed=AsyncMock())
    monkeypatch.setattr(routes, "N8NClient", lambda: object())
    monkeypatch.setattr(
        routes, "NotificationAutomationService", lambda **kwargs: notifications
    )
    request = EmailSendResultRequest(
        event_id=f"email:{email.id}:send:v1", status="sent", external_message_id="msg"
    )
    first = asyncio.run(routes.email_send_result(email.id, request, db, None))
    second = asyncio.run(routes.email_send_result(email.id, request, db, None))
    assert not first["ignored"] and second["ignored"]
    assert notifications.email_sent.await_count == 1


def test_sales_agent_cannot_list_another_employees_appointments():
    from app.services.appointment_service import AppointmentPermissionDeniedError

    repository = Mock()
    service = AppointmentService(
        repository, Mock(), SimpleNamespace(role=UserRole.SALES_AGENT, employee_id=1)
    )
    with pytest.raises(AppointmentPermissionDeniedError):
        service.list_appointments(employee_id=2)
    repository.list_appointments.assert_not_called()


def test_provider_delivery_claim_cannot_repeat(email_db):
    db, repo, email, _ = email_db
    start_sending(repo, email)
    assert repo.claim_provider_delivery(email=email)
    assert not repo.claim_provider_delivery(email=email)
    with Session(db.bind) as second:
        other = OutboundEmailRepository(second)
        assert not other.claim_provider_delivery(email=other.get_by_id(email.id))


@pytest.mark.parametrize(
    "state",
    [
        Status.PENDING_APPROVAL,
        Status.APPROVED,
        Status.REJECTED,
        Status.FAILED,
        Status.SENT,
    ],
)
def test_provider_claim_requires_dispatched_state(email_db, state):
    db, repo, email, _ = email_db
    email.status = state
    db.commit()
    assert not repo.claim_provider_delivery(email=email)
    assert email.delivery_claimed_at is None


def test_claim_endpoint_returns_only_approved_database_content(email_db):
    from app.routers.n8n_integrations import claim_email_send
    from app.schemas.n8n import EmailClaimRequest
    from fastapi import HTTPException

    db, repo, email, _ = email_db
    start_sending(repo, email)
    with pytest.raises(HTTPException) as error:
        claim_email_send(email.id, EmailClaimRequest(event_id="wrong"), db, None)
    assert error.value.status_code == 400
    request = EmailClaimRequest(event_id=f"email:{email.id}:send:v1")
    result = claim_email_send(email.id, request, db, None)
    assert result["claimed"]
    assert result["email"]["body"] == email.body
    assert "email" not in claim_email_send(email.id, request, db, None)


def test_claim_endpoint_requires_authentication(monkeypatch):
    monkeypatch.setenv("N8N_SHARED_SECRET", "test-internal-secret")
    with TestClient(app) as client:
        response = client.post(
            "/integrations/n8n/emails/1/claim-send",
            json={"event_id": "email:1:send:v1"},
        )
        assert response.status_code == 401


def test_archived_email_cannot_be_claimed_or_completed(email_db):
    from datetime import datetime, timezone

    db, repo, email, lead = email_db
    email.status = Status.SENDING
    email.automation_archived_at = datetime.now(timezone.utc)
    db.commit()
    assert repo.claim_provider_delivery(email=email) is False
    assert (
        repo.apply_delivery_result(
            email=email, status="sent", external_message_id="late"
        )
        is False
    )
    db.refresh(email)
    assert email.status == Status.SENDING
    assert email.external_message_id is None


def test_archived_calendar_never_reaches_provider():
    from datetime import datetime, timezone

    appointment = SimpleNamespace(automation_archived_at=datetime.now(timezone.utc))
    service = AppointmentAutomationService(
        n8n_client=Mock(), appointment_repository=Mock(), lead_repository=Mock()
    )
    with pytest.raises(CalendarDispatchSkipped, match="Archived"):
        service._prepare_dispatch(
            appointment=appointment, operation="create", retry_claim=None
        )
    service.appointment_repository.mark_calendar_sync_started.assert_not_called()


def test_archived_appointment_cannot_be_modified_by_admin():
    from datetime import datetime, timezone
    from app.services.appointment_service import AppointmentPermissionDeniedError

    repository = Mock()
    repository.get_by_id_for_update.return_value = SimpleNamespace(
        automation_archived_at=datetime.now(timezone.utc)
    )
    service = AppointmentService(
        repository=repository,
        lead_repository=Mock(),
        current_user=SimpleNamespace(role=UserRole.ADMIN),
    )
    with pytest.raises(AppointmentPermissionDeniedError):
        service.complete_appointment(appointment_id=5)
    repository.update_status.assert_not_called()
