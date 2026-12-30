import asyncio
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

import app.model_registry  # noqa: F401  (register all tables)
from app.agent.tools.safe_sql_executor import SafeSQLExecutor, SQLValidationError
from app.database import Base
from app.models.account import AccountModel
from app.models.employee import EmployeeModel
from app.models.lead import LeadModel
from app.models.opportunity import OpportunityModel
from app.models.outbound_email import OutboundEmailModel, OutboundEmailStatus
from app.models.product import ProductModel
from app.models.user import UserModel, UserRole
from app.repositories.opportunity_repository import OpportunityRepository
from app.repositories.outbound_email_repository import OutboundEmailRepository
from app.routers.n8n_integrations import get_due_follow_ups, prepare_follow_up
from app.schemas.n8n import PrepareFollowUpRequest
from app.services.follow_up_helpers import build_follow_up_idempotency_key
from app.services.outbound_email_service import OutboundEmailService


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    models = (
        EmployeeModel,
        UserModel,
        ProductModel,
        AccountModel,
        OpportunityModel,
        LeadModel,
        OutboundEmailModel,
    )
    Base.metadata.create_all(engine, tables=[model.__table__ for model in models])
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


def test_opportunity_details_returns_full_record_within_scope(db):
    db.add(EmployeeModel(id=1, name="Agent", role="sales_agent"))
    db.add(ProductModel(id=1, name="Product", sales_price=1))
    db.add(
        OpportunityModel(
            id=1,
            external_id="X1",
            employee_id=1,
            product_id=1,
            deal_stage="Won",
            engage_date=date(2026, 1, 1),
        )
    )
    db.commit()
    repository = OpportunityRepository(db)

    details = repository.get_details_by_external_id("X1", allowed_employee_ids={1})

    assert details["external_id"] == "X1"
    assert details["sales_agent"] == "Agent"
    assert details["product"] == "Product"
    assert details["account"] is None
    assert repository.get_details_by_external_id("X1", allowed_employee_ids={2}) is None
    assert repository.get_details_by_external_id("missing") is None


@pytest.mark.parametrize(
    "query",
    [
        "SELECT query_to_xml('select password_hash from users', true, true, '')",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT pg_sleep(4)",
        "SELECT set_config('statement_timeout', '0', true)",
        "SELECT name, pg_sleep(1) FROM employees",
        "SELECT name FROM employees WHERE id IN (SELECT lo_import('/etc/passwd'))",
        "SELECT * FROM generate_series(1, 100000000)",
        "SELECT repeat('x', 100000000)",
        "SELECT current_user",
        "SELECT * FROM other_schema.employees",
        "SELECT * FROM users",
    ],
)
def test_analytics_sql_rejects_unsafe_queries(query):
    with pytest.raises(SQLValidationError):
        SafeSQLExecutor(engine=None).validate(query)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT COUNT(*), SUM(close_value), AVG(close_value), MIN(close_value), MAX(close_value) FROM opportunities",
        "SELECT ROUND(CAST(AVG(close_value) AS numeric), 2), COALESCE(SUM(close_value), 0) FROM opportunities",
        "SELECT COUNT(*) FILTER (WHERE deal_stage = 'Won') * 100.0 / NULLIF(COUNT(*), 0) FROM opportunities",
        "SELECT DATE_TRUNC('month', close_date), EXTRACT(YEAR FROM close_date), TO_CHAR(close_date, 'YYYY-MM') FROM opportunities",
        "SELECT EXTRACT(DAY FROM CURRENT_TIMESTAMP - engage_date), CURRENT_DATE - engage_date FROM opportunities",
        "SELECT LOWER(name), UPPER(name), TRIM(name), LENGTH(name), CONCAT(name, 'x') FROM employees",
        "SELECT CASE WHEN close_value > 0 AND deal_stage = 'Won' OR close_value IS NULL THEN 1 ELSE 0 END FROM opportunities",
        "SELECT ROW_NUMBER() OVER (ORDER BY id), RANK() OVER (ORDER BY id), DENSE_RANK() OVER (ORDER BY id), LAG(id) OVER (ORDER BY id), LEAD(id) OVER (ORDER BY id) FROM employees",
        "SELECT ABS(close_value), STRING_AGG(deal_stage, ',') FROM opportunities GROUP BY close_value",
        "SELECT name FROM public.employees e WHERE EXISTS (SELECT 1 FROM opportunities o WHERE o.employee_id = e.id)",
    ],
)
def test_analytics_sql_allows_reporting_queries(query):
    SafeSQLExecutor(engine=None).validate(query)


@pytest.mark.parametrize(
    "employee_id, assigned, creator, allowed",
    [
        (None, None, 99, False),
        (None, None, 5, True),
        (7, 7, 99, True),
        (7, 8, 99, False),
    ],
)
def test_sales_agent_email_access(employee_id, assigned, creator, allowed):
    service = OutboundEmailService(
        repository=None,
        lead_repository=None,
        current_user=SimpleNamespace(
            id=5, employee_id=employee_id, role=UserRole.SALES_AGENT
        ),
    )
    lead = SimpleNamespace(assigned_employee_id=assigned, created_by_user_id=creator)
    assert service._can_access_lead(lead) is allowed


def test_prepared_follow_ups_do_not_hide_newer_due_leads(db, monkeypatch):
    monkeypatch.delenv("AUTOMATION_RECORDS_NOT_BEFORE", raising=False)
    start = datetime.now(timezone.utc) - timedelta(days=10)
    leads = [
        LeadModel(
            full_name=f"Lead {i}",
            email=f"lead{i}@example.com",
            created_by_user_id=1,
            next_follow_up_at=start + timedelta(hours=i),
        )
        for i in range(7)
    ]
    db.add_all(leads)
    db.commit()
    for lead in leads:
        db.refresh(lead)
    for lead in leads[:4]:
        db.add(
            OutboundEmailModel(
                lead_id=lead.id,
                recipient_email=lead.email,
                subject="s",
                body="b",
                created_by_user_id=1,
                status=OutboundEmailStatus.REJECTED,
                idempotency_key=build_follow_up_idempotency_key(
                    lead_id=lead.id, next_follow_up_at=lead.next_follow_up_at
                ),
            )
        )
    db.commit()

    result = get_due_follow_ups(limit=2, db=db, _=None)

    assert result["count"] == 2
    assert [item["lead_id"] for item in result["items"]] == [leads[4].id, leads[5].id]


def test_planner_prompt_describes_every_executable_tool():
    from app.agent.context import AgentUserContext
    from app.agent.crm_agent import CRMAgent
    from app.agent.crm_tool_executor import CRMToolExecutor

    llm = Mock()
    llm.chat.return_value = '{"action": "final", "answer": "ok"}'
    CRMAgent(
        llm, None, AgentUserContext(user_id=1, role="admin", employee_id=None)
    )._plan("hi")

    prompt = llm.chat.call_args.kwargs["messages"][0]["content"]
    assert [
        name for name in CRMToolExecutor.TOOL_PERMISSIONS if name not in prompt
    ] == []


def test_failed_analytics_query_returns_error_without_database_details():
    from app.agent.crm_tool_executor import CRMToolExecutor

    analytics = Mock()
    analytics.run.side_effect = ProgrammingError(
        "SELECT secret_column", {}, Exception("column does not exist")
    )
    executor = CRMToolExecutor(
        opportunity_service=None,
        lead_service=None,
        appointment_service=None,
        lead_conversion_service=None,
        automation_service=None,
        email_service=None,
        sql_analytics_tool=analytics,
        current_user=SimpleNamespace(role=UserRole.ADMIN),
    )

    result = asyncio.run(executor.execute("analyze_crm", {"question": "q"}))

    assert result["ok"] is False
    assert result["error"]["code"] == "sql_execution_error"
    assert "secret_column" not in result["error"]["message"]


def _follow_up_email(db, lead, status):
    email = OutboundEmailModel(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject="s",
        body="b",
        created_by_user_id=1,
        status=status,
        idempotency_key=build_follow_up_idempotency_key(
            lead_id=lead.id, next_follow_up_at=lead.next_follow_up_at
        ),
    )
    db.add(email)
    db.commit()
    return email


@pytest.mark.parametrize("outcome", ["rejected", "failed"])
@pytest.mark.parametrize("rescheduled", [False, True])
def test_undelivered_follow_up_is_retried_later(db, outcome, rescheduled):
    lead = LeadModel(
        full_name="Lead",
        email="lead@example.com",
        created_by_user_id=1,
        next_follow_up_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    email = _follow_up_email(
        db,
        lead,
        OutboundEmailStatus.PENDING_APPROVAL
        if outcome == "rejected"
        else OutboundEmailStatus.SENDING,
    )
    if rescheduled:  # A date chosen after the draft was prepared must be kept.
        lead.next_follow_up_at = datetime.now(timezone.utc) + timedelta(days=30)
        db.commit()
        db.refresh(lead)
    before = lead.next_follow_up_at

    repository = OutboundEmailRepository(db)
    if outcome == "rejected":
        repository.reject(email=email)
    else:
        repository.apply_delivery_result(email=email, status="failed", error="x")
    db.refresh(lead)

    if rescheduled:
        assert lead.next_follow_up_at == before
    else:
        assert lead.next_follow_up_at - before > timedelta(days=3)
    assert lead.last_contacted_at is None


def test_rejecting_a_manual_email_keeps_the_follow_up_date(db):
    lead = LeadModel(
        full_name="Lead",
        email="lead@example.com",
        created_by_user_id=1,
        next_follow_up_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    db.add(lead)
    db.commit()
    db.refresh(lead)
    before = lead.next_follow_up_at
    repository = OutboundEmailRepository(db)
    email = repository.create_pending(
        lead_id=lead.id,
        recipient_email=lead.email,
        subject="s",
        body="b",
        created_by_user_id=1,
    )
    repository.reject(email=email)
    db.refresh(lead)
    assert lead.next_follow_up_at == before


def test_follow_up_draft_belongs_to_the_lead_creator(db, monkeypatch):
    monkeypatch.delenv("AUTOMATION_RECORDS_NOT_BEFORE", raising=False)
    due = datetime.now(timezone.utc) - timedelta(days=1)
    lead = LeadModel(
        full_name="Lead",
        email="lead@example.com",
        created_by_user_id=42,
        next_follow_up_at=due,
    )
    db.add(lead)
    db.commit()
    result = prepare_follow_up(
        lead.id, PrepareFollowUpRequest(subject="s", body="b"), db=db, _=None
    )
    assert db.get(OutboundEmailModel, result["email_id"]).created_by_user_id == 42


def _sanitize(tool_name, arguments, message="q"):
    from app.agent.context import AgentUserContext
    from app.agent.crm_agent import AgentDecision, CRMAgent

    agent = CRMAgent(
        None, None, AgentUserContext(user_id=1, role="admin", employee_id=None)
    )
    return agent._sanitize_decision(
        AgentDecision(action="tool", tool_name=tool_name, arguments=arguments), message
    ).arguments


def test_model_times_without_offset_use_the_application_timezone():
    result = _sanitize(
        "check_employee_availability",
        {
            "scheduled_start": "2026-12-28T15:00:00+02:00",
            "scheduled_end": "2026-12-28T16:00:00",
        },
    )
    assert result["scheduled_start"] == "2026-12-28T15:00:00+02:00"
    assert datetime.fromisoformat(result["scheduled_end"]).utcoffset() is not None
    assert _sanitize("list_appointments", {"start_from": "tomorrow"}) == {
        "start_from": "tomorrow"
    }


def test_analytics_question_is_the_users_own_text():
    assert _sanitize("analyze_crm", {"question": "corrupted"}, "كام صفقة؟") == {
        "question": "كام صفقة؟"
    }


@pytest.mark.parametrize(
    "matches, code",
    [([7], None), ([], "lead_assignee_not_found"), ([7, 8], "lead_assignee_ambiguous")],
)
def test_availability_resolves_employee_name_instead_of_guessed_id(matches, code):
    from app.agent.crm_tool_executor import CRMToolExecutor

    appointments, leads = Mock(), Mock()
    appointments.check_employee_availability.return_value = {"available": True}
    leads.employee_repository.find_by_name.return_value = [
        SimpleNamespace(id=i) for i in matches
    ]
    executor = CRMToolExecutor(
        opportunity_service=None,
        lead_service=leads,
        appointment_service=appointments,
        lead_conversion_service=None,
        automation_service=None,
        email_service=None,
        sql_analytics_tool=None,
        current_user=SimpleNamespace(role=UserRole.ADMIN),
    )
    result = asyncio.run(
        executor.execute(
            "check_employee_availability",
            {
                "employee_id": 3,
                "employee_name": "Sara",
                "scheduled_start": "2026-12-28T14:00:00+02:00",
                "scheduled_end": "2026-12-28T15:00:00+02:00",
            },
        )
    )
    if code is None:
        assert (
            appointments.check_employee_availability.call_args.kwargs["employee_id"]
            == 7
        )
    else:
        assert result["error"]["code"] == code
        appointments.check_employee_availability.assert_not_called()


@pytest.mark.parametrize(
    "message, start, expected",
    [
        ("سارة فاضية بكرة الساعة 2؟", 2, 14),
        ("Is Sara free tomorrow at 2?", 2, 14),
        ("بكرة الساعة 2 الفجر", 2, 2),
        ("tomorrow at 5 am", 5, 5),
        ("tomorrow at 02:00", 2, 2),
        ("بكرة الساعة 11 الصبح", 11, 11),
        ("بكرة الساعة 3 العصر", 15, 15),
    ],
)
def test_unqualified_early_hours_mean_the_afternoon(message, start, expected):
    result = _sanitize(
        "check_employee_availability",
        {
            "scheduled_start": f"2026-12-28T{start:02}:00:00+02:00",
            "scheduled_end": f"2026-12-28T{start + 1:02}:00:00+02:00",
        },
        message,
    )
    assert datetime.fromisoformat(result["scheduled_start"]).hour == expected
    assert datetime.fromisoformat(result["scheduled_end"]).hour == expected + 1


@pytest.mark.parametrize(
    "message, expected",
    [
        ("احجز بعد بكرة الساعة 5", "احجز يوم 2026-12-29 الساعة 5"),
        ("احجز بعد بكره", "احجز يوم 2026-12-29"),
        ("بعد غد الساعة 5", "يوم 2026-12-29 الساعة 5"),
        ("مواعيد بكرة", "مواعيد يوم 2026-12-28"),
        ("انقله لبعد بكرة", "انقله ليوم 2026-12-29"),
        ("وبكرة؟", "ويوم 2026-12-28؟"),
        ("المواعيد الملغية", "المواعيد الملغية"),
    ],
)
def test_arabic_relative_days_become_dates(message, expected):
    from app.agent.crm_agent import CRMAgent

    now = datetime(2026, 12, 27, 23, 0, tzinfo=timezone(timedelta(hours=2)))
    assert CRMAgent(None, None, None)._resolve_arabic_days(message, now) == expected


def test_tool_times_reach_the_model_in_local_time():
    from app.agent.crm_agent import APP_TIMEZONE, to_local_times

    utc = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    result = to_local_times(
        {
            "ok": True,
            "data": {
                "items": [
                    {
                        "id": 1,
                        "start": utc.isoformat(),
                        "raw": utc,
                        "notes": "2026-12-09T10:00 call",
                        "close_date": "2026-12-09",
                        "none": None,
                    }
                ]
            },
        }
    )
    item = result["data"]["items"][0]
    assert (
        item["start"]
        == item["raw"]
        == utc.astimezone(APP_TIMEZONE).strftime("%Y-%m-%d %H:%M")
    )
    assert (item["id"], item["notes"], item["close_date"], item["none"]) == (
        1,
        "2026-12-09T10:00 call",
        "2026-12-09",
        None,
    )


@pytest.mark.parametrize(
    "assigned, creator_employee, configured, expected",
    [
        (1, 2, "Office", "Assigned Agent"),
        (None, 2, "Office", "Creator Agent"),
        (3, 2, "Office", "Creator Agent"),  # the assigned employee has left
        (None, None, " Office ", "Office"),
        (None, None, "", None),
    ],
)
def test_follow_up_sender_is_a_real_name_or_nothing(
    db, monkeypatch, assigned, creator_employee, configured, expected
):
    monkeypatch.delenv("AUTOMATION_RECORDS_NOT_BEFORE", raising=False)
    monkeypatch.setenv("FOLLOWUP_SENDER_NAME", configured)
    db.add_all(
        [
            EmployeeModel(id=1, name="Assigned Agent", role="sales_agent"),
            EmployeeModel(id=2, name="Creator Agent", role="sales_agent"),
            EmployeeModel(id=3, name="Left", role="sales_agent", is_active=False),
        ]
    )
    db.add(
        UserModel(
            id=1,
            email="u@example.com",
            password_hash="x",
            role=UserRole.ADMIN,
            employee_id=creator_employee,
        )
    )
    db.add(
        LeadModel(
            full_name="Lead",
            email="lead@example.com",
            created_by_user_id=1,
            assigned_employee_id=assigned,
            next_follow_up_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
    )
    db.commit()
    assert (
        get_due_follow_ups(limit=5, db=db, _=None)["items"][0]["sender_name"]
        == expected
    )
