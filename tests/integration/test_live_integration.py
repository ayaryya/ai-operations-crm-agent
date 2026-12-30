"""Opt-in tests against disposable services from compose.integration.yml."""

import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from app.main import app
from app.database import Base
from app.models.employee import EmployeeModel
from app.models.user import UserModel, UserRole
from app.models.lead import LeadModel, LeadStatus
from app.models.outbound_email import OutboundEmailModel, OutboundEmailStatus
from app.models.appointment import CalendarSyncStatus
from app.repositories.appointment_repository import (
    AppointmentRepository,
    AppointmentOverlapError,
)
from app.repositories.lead_repository import LeadRepository
from app.repositories.outbound_email_repository import (
    OutboundEmailRepository,
    EmailStateConflict,
)
from app.integrations.n8n.appointment_dispatch_service import (
    AppointmentAutomationService,
)
from app.integrations.n8n.client import N8NClient
from app.routers.n8n_integrations import calendar_sync_result, email_send_result
from app.schemas.n8n import CalendarSyncResultRequest, EmailSendResultRequest

pytestmark = pytest.mark.skipif(
    os.getenv("CRM_RUN_INTEGRATION") != "1",
    reason="Requires disposable integration containers",
)
URL = "postgresql+psycopg://crm_test:crm_test_local_only@127.0.0.1:55439/crm_integration_test"
WEBHOOK = "http://127.0.0.1:15679/webhook/crm-integration-echo"


@pytest.fixture(scope="session")
def echo_ready():
    # The container can be running before n8n publishes its test webhook.
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            response = httpx.post(WEBHOOK, json={"readiness_probe": True}, timeout=2)
            if response.status_code == 200:
                return
            if response.status_code not in {404, 503}:
                response.raise_for_status()
        except httpx.TransportError:
            pass
        time.sleep(0.5)
    pytest.fail("Disposable n8n echo webhook was not ready within 45 seconds")


@pytest.fixture
def pg(monkeypatch, echo_ready):
    admin = create_engine(URL, connect_args={"connect_timeout": 5})
    schema = "test_" + uuid4().hex
    with admin.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS btree_gist"))
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        URL,
        connect_args={
            "options": f"-csearch_path={schema},public",
            "connect_timeout": 5,
        },
    )
    try:
        Base.metadata.create_all(engine, checkfirst=False)
        for key in [
            "N8N_APPOINTMENT_WEBHOOK_URL",
            "N8N_EMAIL_WEBHOOK_URL",
            "N8N_NOTIFICATION_WEBHOOK_URL",
        ]:
            monkeypatch.setenv(key, WEBHOOK)
        monkeypatch.setenv("N8N_SHARED_SECRET", "integration-only-secret")
        with Session(engine, expire_on_commit=False) as db:
            employee = EmployeeModel(name="Integration employee", role="sales_agent")
            db.add(employee)
            db.flush()
            user = UserModel(
                email="integration@example.invalid",
                password_hash="unused",
                role=UserRole.ADMIN,
                employee_id=employee.id,
            )
            db.add(user)
            db.flush()
            lead = LeadModel(
                full_name="Integration lead",
                email="lead@example.invalid",
                created_by_user_id=user.id,
                assigned_employee_id=employee.id,
                status=LeadStatus.QUALIFIED,
            )
            db.add(lead)
            db.commit()
            yield db, employee, user, lead
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def echo_responses(monkeypatch):
    received = []
    original = httpx.AsyncClient.post

    async def capture(self, url, **kwargs):
        response = await original(self, url, **kwargs)
        response.raise_for_status()
        data = response.json()
        if isinstance(data, list):
            data = data[0]
        received.append(data)
        return response

    monkeypatch.setattr(httpx.AsyncClient, "post", capture)
    return received


def new_appointment(db, employee, user, lead):
    now = datetime.now(timezone.utc) + timedelta(days=1)
    return AppointmentRepository(db).create(
        lead_id=lead.id,
        employee_id=employee.id,
        scheduled_start=now,
        scheduled_end=now + timedelta(hours=1),
        created_by_user_id=user.id,
        notes="Integration only",
    )


def test_calendar_create_update_cancel_roundtrip(pg, echo_responses):
    db, employee, user, lead = pg
    repo = AppointmentRepository(db)
    appointment = new_appointment(*pg)
    service = AppointmentAutomationService(
        n8n_client=N8NClient(),
        appointment_repository=repo,
        lead_repository=LeadRepository(db),
    )
    for operation in ["create", "update", "cancel"]:
        if operation == "update":
            repo.update_schedule(
                appointment=appointment,
                scheduled_start=appointment.scheduled_start + timedelta(days=1),
                scheduled_end=appointment.scheduled_end + timedelta(days=1),
            )
        elif operation == "cancel":
            repo.cancel(appointment=appointment, cancelled_by_user_id=user.id)
        method = {
            "create": service.dispatch,
            "update": service.dispatch_update,
            "cancel": service.dispatch_cancel,
        }[operation]
        asyncio.run(method(appointment_id=appointment.id))
        echoed = echo_responses[-1]
        assert echoed["headers"]["x-internal-secret"] == "integration-only-secret"
        payload = echoed["body"]
        assert (
            payload["sync_attempt"] == appointment.calendar_sync_version_attempts == 1
        )
        assert payload["event_id"].endswith(
            f"calendar-{operation}:v{appointment.calendar_sync_version}"
        )
        callback = CalendarSyncResultRequest(
            event_id=payload["event_id"],
            sync_attempt=payload["sync_attempt"],
            status="synced",
            google_event_id="integration-event",
            google_calendar_id="integration-calendar",
        )
        result = asyncio.run(calendar_sync_result(appointment.id, callback, db, None))
        assert result["calendar_sync_status"] == "synced"
    old = CalendarSyncResultRequest(
        event_id=f"appointment:{appointment.id}:calendar-create:v1",
        sync_attempt=1,
        status="failed",
    )
    assert (
        asyncio.run(calendar_sync_result(appointment.id, old, db, None))["reason"]
        == "stale_callback"
    )
    db.refresh(appointment)
    assert appointment.calendar_sync_status == CalendarSyncStatus.SYNCED


def test_postgres_prevents_concurrent_overlapping_bookings(pg):
    db, employee, user, lead = pg
    start = datetime.now(timezone.utc) + timedelta(days=1)
    barrier = Barrier(2)

    def book():
        with Session(db.bind) as session:
            barrier.wait(timeout=10)
            try:
                AppointmentRepository(session).create(
                    lead_id=lead.id,
                    employee_id=employee.id,
                    scheduled_start=start,
                    scheduled_end=start + timedelta(hours=1),
                    created_by_user_id=user.id,
                    notes=None,
                )
                return True
            except AppointmentOverlapError:
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: book(), range(2))) == [False, True]


def test_postgres_email_claim_and_callbacks(pg, echo_responses):
    db, employee, user, lead = pg
    repo = OutboundEmailRepository(db)
    email = repo.create_pending(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject="Integration only",
        body="No actual delivery",
        created_by_user_id=user.id,
    )
    repo.approve(email=email, approved_by_user_id=user.id)
    barrier = Barrier(2)

    def claim():
        with Session(db.bind) as session:
            repository = OutboundEmailRepository(session)
            item = repository.get_by_id(email.id)
            barrier.wait(timeout=10)
            try:
                repository.mark_sending(email=item)
                return True
            except EmailStateConflict:
                return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: claim(), range(2))) == [False, True]
    asyncio.run(
        N8NClient().send_email_requested(
            email_id=email.id,
            lead_id=lead.id,
            recipient_email=lead.email,
            subject=email.subject,
            body=email.body,
        )
    )
    payload = echo_responses[-1]["body"]
    callback = EmailSendResultRequest(
        event_id=payload["event_id"],
        status="sent",
        external_message_id="synthetic-message",
    )
    assert not asyncio.run(email_send_result(email.id, callback, db, None))["ignored"]
    db.refresh(lead)
    due = lead.next_follow_up_at
    assert asyncio.run(email_send_result(email.id, callback, db, None))["ignored"]
    late = EmailSendResultRequest(
        event_id=payload["event_id"], status="failed", error="Late failure"
    )
    assert asyncio.run(email_send_result(email.id, late, db, None))["ignored"]
    db.refresh(lead)
    db.refresh(email)
    assert lead.next_follow_up_at == due
    assert email.status == OutboundEmailStatus.SENT


def test_provider_claim_has_one_winner_on_postgres(pg):
    db, employee, user, lead = pg
    repo = OutboundEmailRepository(db)
    email = repo.create_pending(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject="Provider claim test",
        body="No actual delivery",
        created_by_user_id=user.id,
    )
    repo.approve(email=email, approved_by_user_id=user.id)
    repo.mark_sending(email=email)
    barrier = Barrier(2)

    def claim():
        with Session(db.bind) as session:
            repository = OutboundEmailRepository(session)
            item = repository.get_by_id(email.id)
            barrier.wait(timeout=10)
            return repository.claim_provider_delivery(email=item)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: claim(), range(2))) == [False, True]


def test_archived_calendar_cannot_be_claimed_for_retry(pg):
    db, employee, user, lead = pg
    appointment = new_appointment(*pg)
    appointment.calendar_sync_status = CalendarSyncStatus.FAILED
    appointment.calendar_sync_operation = "create"
    appointment.calendar_sync_version_attempts = 0
    appointment.updated_at = datetime.now(timezone.utc) - timedelta(hours=1)
    appointment.automation_archived_at = datetime.now(timezone.utc)
    db.commit()
    repo = AppointmentRepository(db)
    assert repo.list_retry_candidates(now=datetime.now(timezone.utc)) == []
    assert (
        repo.try_claim_calendar_retry(
            appointment_id=appointment.id,
            expected_version=appointment.calendar_sync_version,
            expected_operation="create",
            expected_attempts=0,
        )
        is False
    )


def test_calendar_provider_claim_has_one_winner_and_rejects_stale_version(pg):
    from app.routers.n8n_integrations import claim_calendar_sync
    from app.schemas.n8n import CalendarClaimRequest

    db, employee, user, lead = pg
    appointment = new_appointment(*pg)
    repo = AppointmentRepository(db)
    repo.mark_calendar_sync_started(appointment=appointment)
    identifier, version, attempt = (
        appointment.id,
        appointment.calendar_sync_version,
        appointment.calendar_sync_version_attempts,
    )
    barrier = Barrier(8)

    def claim(_):
        with Session(db.get_bind()) as other:
            barrier.wait()
            return claim_calendar_sync(
                identifier,
                CalendarClaimRequest(
                    event_id=f"appointment:{identifier}:calendar-create:v{version}",
                    sync_attempt=attempt,
                ),
                other,
                None,
            )["claimed"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(claim, range(8))).count(True) == 1
    db.expire_all()
    assert claim_calendar_sync(
        identifier,
        CalendarClaimRequest(
            event_id=f"appointment:{identifier}:calendar-update:v{version + 1}",
            sync_attempt=attempt,
        ),
        db,
        None,
    ) == {"claimed": False}


def test_human_email_approval_callbacks_and_bounded_read_load(pg, monkeypatch):
    from fastapi.testclient import TestClient
    from app.database import get_db
    from app.security.tokens import create_access_token
    from unittest.mock import AsyncMock, Mock
    import statistics

    db, employee, user, lead = pg
    repo = OutboundEmailRepository(db)
    email = repo.create_pending(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject="Approval test",
        body="Synthetic data",
        created_by_user_id=user.id,
    )
    identifier = email.id
    sent = AsyncMock()
    monkeypatch.setattr(N8NClient, "send_email_requested", sent)
    monkeypatch.setattr("app.security.audit.logger.info", Mock())

    def database():
        with Session(db.get_bind()) as session:
            yield session

    app.dependency_overrides[get_db] = database
    headers = {
        "Authorization": "Bearer " + create_access_token(user.id, user.password_hash)
    }
    internal = {"X-Internal-Secret": "integration-only-secret"}
    try:
        with TestClient(app) as client:
            assert client.post(f"/emails/{identifier}/approve").status_code == 401
            assert (
                client.post(
                    f"/integrations/n8n/emails/{identifier}/claim-send",
                    json={"event_id": f"email:{identifier}:send:v1"},
                    headers=internal,
                ).json()["claimed"]
                is False
            )
            with ThreadPoolExecutor(max_workers=8) as pool:
                codes = list(
                    pool.map(
                        lambda _: (
                            client.post(
                                f"/emails/{identifier}/approve", headers=headers
                            ).status_code
                        ),
                        range(16),
                    )
                )
            assert codes.count(200) == 1 and codes.count(409) == 15
            assert sent.await_count == 1
            claim = f"/integrations/n8n/emails/{identifier}/claim-send"
            assert (
                client.post(
                    claim,
                    json={"event_id": f"email:{identifier}:send:v1"},
                    headers=internal,
                ).json()["claimed"]
                is True
            )
            assert (
                client.post(
                    claim,
                    json={"event_id": f"email:{identifier}:send:v1"},
                    headers=internal,
                ).json()["claimed"]
                is False
            )
            callback = f"/integrations/n8n/emails/{identifier}/send-result"
            payload = {
                "event_id": f"email:{identifier}:send:v1",
                "status": "sent",
                "external_message_id": "synthetic-provider-id",
            }
            assert client.post(callback, json=payload).status_code == 401
            assert (
                client.post(callback, json=payload, headers=internal).status_code == 200
            )
            db.expire_all()
            before = db.get(LeadModel, lead.id).last_contacted_at
            assert (
                client.post(callback, json=payload, headers=internal).status_code == 200
            )
            assert (
                client.post(
                    callback,
                    json={**payload, "status": "failed", "error": "late"},
                    headers=internal,
                ).status_code
                == 200
            )
            db.expire_all()
            assert (
                db.get(OutboundEmailModel, identifier).status
                == OutboundEmailStatus.SENT
            )
            assert db.get(LeadModel, lead.id).last_contacted_at == before

            def read(_):
                start = time.monotonic()
                response = client.get("/appointments", headers=headers)
                return response.status_code, time.monotonic() - start

            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(read, range(120)))
            assert all(code == 200 for code, _ in results)
            print(
                "VALIDATION_LOAD requests=120 concurrency=8 errors=0 p95_seconds="
                + str(round(sorted(t for _, t in results)[113], 3))
            )
    finally:
        app.dependency_overrides.clear()


def test_old_leads_are_excluded_from_scheduled_followups(pg, monkeypatch):
    db, employee, user, lead = pg
    now = datetime.now(timezone.utc)
    lead.created_at = now - timedelta(days=30)
    lead.next_follow_up_at = now - timedelta(days=1)
    db.commit()
    monkeypatch.setenv(
        "AUTOMATION_RECORDS_NOT_BEFORE", (now - timedelta(days=2)).isoformat()
    )
    assert LeadRepository(db).list_due_follow_ups(now=now) == []
    lead.created_at = now - timedelta(days=1)
    db.commit()
    assert [item.id for item in LeadRepository(db).list_due_follow_ups(now=now)] == [
        lead.id
    ]


def test_email_transport_uncertainty_is_not_automatically_resent(pg, monkeypatch):
    from app.integrations.n8n.email_dispatch_service import EmailAutomationService
    from app.integrations.n8n.client import N8NIntegrationError
    from unittest.mock import AsyncMock

    db, employee, user, lead = pg
    repo = OutboundEmailRepository(db)
    email = repo.create_pending(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject="Transport outage",
        body="Synthetic test",
        created_by_user_id=user.id,
    )
    repo.approve(email=email, approved_by_user_id=user.id)
    client = N8NClient()
    client.send_email_requested = AsyncMock(side_effect=N8NIntegrationError("timeout"))
    service = EmailAutomationService(n8n_client=client, repository=repo)
    with pytest.raises(N8NIntegrationError):
        asyncio.run(service.dispatch(email_id=email.id))
    db.refresh(email)
    assert email.status == OutboundEmailStatus.SENDING
    with pytest.raises(N8NIntegrationError):
        asyncio.run(service.dispatch(email_id=email.id))
    assert client.send_email_requested.await_count == 1


def test_appointment_pages_book_move_and_cancel(pg, echo_responses, monkeypatch):
    from fastapi.testclient import TestClient
    from app.database import get_db
    from app.security.tokens import create_access_token

    db, employee, user, lead = pg

    def database():
        with Session(db.get_bind()) as session:
            yield session

    app.dependency_overrides[get_db] = database
    headers = {
        "Authorization": "Bearer " + create_access_token(user.id, user.password_hash)
    }
    start = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=2)
    times = lambda hours: {
        "scheduled_start": (start + timedelta(hours=hours)).isoformat(),
        "scheduled_end": (start + timedelta(hours=hours, minutes=30)).isoformat(),
    }
    try:
        with TestClient(app) as client:
            post = lambda path, body=None: client.post(path, json=body, headers=headers)
            item = lambda: client.get("/appointments", headers=headers).json()["items"][
                0
            ]

            def finish_sync(operation):
                payload = next(
                    r["body"]
                    for r in reversed(echo_responses)
                    if f"calendar-{operation}" in str(r["body"].get("event_id"))
                )
                body = CalendarSyncResultRequest(
                    event_id=payload["event_id"],
                    sync_attempt=payload["sync_attempt"],
                    status="synced",
                    google_event_id="page-event",
                    google_calendar_id="page-calendar",
                )
                with Session(db.get_bind()) as session:
                    asyncio.run(calendar_sync_result(item()["id"], body, session, None))

            assert (
                client.post(
                    "/appointments", json={"lead_id": lead.id, **times(0)}
                ).status_code
                == 401
            )
            assert (
                post("/appointments", {"lead_id": 999, **times(0)}).status_code == 404
            )
            assert (
                post(
                    "/appointments",
                    {
                        "lead_id": lead.id,
                        "scheduled_start": "2026-01-01T10:00",
                        "scheduled_end": "2026-01-01T11:00",
                    },
                ).status_code
                == 422
            )
            booked = post(
                "/appointments", {"lead_id": lead.id, "notes": "Page", **times(0)}
            )
            assert (
                booked.status_code == 201 and booked.json()["calendar_started"] is True
            )
            assert (
                post("/appointments", {"lead_id": lead.id, **times(0)}).status_code
                == 409
            )
            path = f"/appointments/{booked.json()['id']}"
            assert (
                item()["can_change"] is False
                and item()["employee_name"] == employee.name
            )
            assert (
                post(path + "/cancel").status_code == 409
            )  # the calendar has not answered yet
            finish_sync("create")
            assert item()["can_change"] is True
            assert (
                post(path + "/reschedule", {**times(-240), "notes": None}).status_code
                == 400
            )
            assert (
                post(path + "/reschedule", {**times(3), "notes": ""}).json()[
                    "calendar_started"
                ]
                is True
            )
            assert item()["notes"] is None and datetime.fromisoformat(
                item()["scheduled_start"]
            ) == start + timedelta(hours=3)
            finish_sync("update")
            assert post(path + "/cancel").json()["status"] == "cancelled"
            assert item()["can_change"] is False
    finally:
        app.dependency_overrides.clear()


def test_deal_and_draft_changes_on_postgres(pg):
    from decimal import Decimal
    from app.models.opportunity import OpportunityModel
    from app.models.product import ProductModel
    from app.repositories.opportunity_repository import OpportunityRepository
    from app.repositories.outbound_email_repository import EmailStateConflict
    from app.services.opportunity_service import (
        OpportunityService,
        OpportunityStageError,
    )

    db, employee, user, lead = pg
    product = ProductModel(name="Integration product", sales_price=10)
    db.add(product)
    db.flush()
    db.add(
        OpportunityModel(
            external_id="RACE",
            employee_id=employee.id,
            product_id=product.id,
            deal_stage="Engaging",
        )
    )
    db.commit()

    def close(stage):
        with Session(db.get_bind()) as session:
            try:
                service = OpportunityService(
                    OpportunityRepository(session), session.get(UserModel, user.id)
                )
                return service.change_stage(
                    external_id="RACE", deal_stage=stage, close_value=70
                )["deal_stage"]
            except OpportunityStageError:
                return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(close, ["Won", "Lost"] * 6))
    assert len([r for r in results if r]) == 1
    deal = OpportunityService(OpportunityRepository(db), user).get_opportunity_details(
        "RACE"
    )
    assert deal["close_value"] == (Decimal(70) if deal["deal_stage"] == "Won" else 0)
    repo = OutboundEmailRepository(db)
    email = repo.create_pending(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject="One",
        body="One",
        created_by_user_id=user.id,
    )
    seen = email.updated_at
    with Session(db.get_bind()) as session:
        other = OutboundEmailRepository(session)
        other.edit_pending(email=other.get_by_id(email.id), subject="Two", body="Two")
    with pytest.raises(EmailStateConflict):
        repo.approve(email=email, approved_by_user_id=user.id, seen=seen)
    db.refresh(email)
    assert (
        repo.approve(
            email=email, approved_by_user_id=user.id, seen=email.updated_at
        ).subject
        == "Two"
    )


def test_home_page_queries_run_on_postgres(pg):
    from types import SimpleNamespace
    from app.models.opportunity import OpportunityModel
    from app.models.product import ProductModel
    from app.services.dashboard_service import build_dashboard
    from app.services.lead_service import LeadService
    from app.services.user_service import UserService
    from app.repositories.user_repository import UserRepository

    db, employee, user, lead = pg
    product = ProductModel(name="Home product", sales_price=10)
    db.add(product)
    db.flush()
    db.add(
        OpportunityModel(
            external_id="HOME",
            employee_id=employee.id,
            product_id=product.id,
            deal_stage="Won",
            close_date=datetime.now(timezone.utc).date(),
            close_value=12.5,
        )
    )
    db.commit()
    new_appointment(*pg)
    agent = SimpleNamespace(
        id=user.id, role=UserRole.SALES_AGENT, employee_id=employee.id
    )
    for viewer in (user, agent):
        data = build_dashboard(db, viewer)
        assert (
            data["deals"]["won_value_this_month"] == 12.5
            and data["counts"]["appointments_to_close"] == 0
        )
    email = OutboundEmailRepository(db).create_pending(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject="One",
        body="One",
        created_by_user_id=user.id,
    )
    LeadService(LeadRepository(db), None, user).update_details(
        lead_id=lead.id, email="corrected@example.invalid"
    )
    db.refresh(email)
    assert email.recipient_email == "corrected@example.invalid"
    row = UserService(UserRepository(db), None, user).list_employees()[0]
    assert (row["open_leads"], row["upcoming_appointments"]) == (1, 1)


def test_parallel_confirmations_have_one_winner():
    from concurrent.futures import ThreadPoolExecutor
    from redis import Redis
    from fastapi import HTTPException
    from app.security.proposals import proposal

    with Redis(host="127.0.0.1", port=16379, socket_timeout=2) as client:
        token = proposal(42, {}, client)

        def consume(_):
            try:
                proposal(42, {}, client, token)
                return True
            except HTTPException as exc:
                assert exc.status_code == 409
                return False

        with ThreadPoolExecutor(max_workers=8) as pool:
            assert sum(pool.map(consume, range(16))) == 1
