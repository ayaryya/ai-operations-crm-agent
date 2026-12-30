from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.model_registry  # noqa: F401
from app.database import Base, get_db
from app.main import app
from app.models.employee import EmployeeModel
from app.models.lead import LeadModel, LeadStatus
from app.models.user import UserModel, UserRole
from app.security.passwords import PasswordHasher
from app.security.tokens import create_access_token

PASSWORD = "correct horse 1"
HASH = PasswordHasher().hash(PASSWORD)
ADMIN, AGENT, LONE_AGENT, EMPLOYEE, MANAGER = 1, 2, 3, 4, 5


@pytest.fixture
def crm(monkeypatch):
    monkeypatch.delenv("AUTOMATION_RECORDS_NOT_BEFORE", raising=False)
    monkeypatch.delenv("N8N_NOTIFICATIONS_ENABLED", raising=False)
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(
        engine,
        tables=[t for t in Base.metadata.sorted_tables if t.name != "appointments"],
    )
    db = sessionmaker(engine, expire_on_commit=False)()
    db.add_all(
        [
            EmployeeModel(id=7, name="Sara Ali", role="sales_agent"),
            EmployeeModel(id=8, name="Omar Zed", role="sales_agent"),
            EmployeeModel(id=9, name="Left", role="sales_agent", is_active=False),
        ]
    )
    db.add_all(
        [
            UserModel(
                id=i,
                email=f"{i}@example.test",
                password_hash=HASH,
                role=role,
                employee_id=employee,
            )
            for i, role, employee in (
                (ADMIN, UserRole.ADMIN, None),
                (AGENT, UserRole.SALES_AGENT, 7),
                (LONE_AGENT, UserRole.SALES_AGENT, None),
                (EMPLOYEE, UserRole.EMPLOYEE, None),
                (MANAGER, UserRole.SALES_MANAGER, None),
            )
        ]
    )
    db.flush()
    db.add_all(
        [
            LeadModel(
                id=1,
                full_name="Assigned",
                email="a@x.test",
                company_name="Nile_Foods",
                created_by_user_id=ADMIN,
                assigned_employee_id=7,
                status=LeadStatus.QUALIFIED,
            ),
            LeadModel(
                id=2,
                full_name="Created",
                phone="0100200",
                created_by_user_id=AGENT,
                assigned_employee_id=8,
                status=LeadStatus.NEW,
            ),
            LeadModel(
                id=3,
                full_name="Foreign",
                email="f@x.test",
                created_by_user_id=ADMIN,
                assigned_employee_id=8,
                status=LeadStatus.CONTACTED,
            ),
            LeadModel(
                id=4,
                full_name="Waiting",
                email="w@x.test",
                created_by_user_id=ADMIN,
                status=LeadStatus.QUALIFIED,
            ),
        ]
    )
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as client:

        def call(user, method, path, **body):
            headers = {
                "Authorization": "Bearer "
                + create_access_token(user, db.get(UserModel, user).password_hash)
            }
            return client.request(method, path, headers=headers, json=body or None)

        call.db, call.client = db, client
        yield call
    app.dependency_overrides.clear()
    db.close()


@pytest.mark.parametrize(
    "user, query, expected",
    [
        (ADMIN, "", [4, 3, 2, 1]),
        (MANAGER, "?status=qualified", [4, 1]),
        (AGENT, "", [2, 1]),
        (LONE_AGENT, "", []),
        (ADMIN, "?search=nile_f", [1]),
        (ADMIN, "?search=%25", []),
        (ADMIN, "?search=3", [3]),
        (ADMIN, "?search=0100", [2]),
        (AGENT, "?search=foreign", []),
    ],
)
def test_lead_list_follows_access_and_filters(crm, user, query, expected):
    page = crm(user, "GET", "/leads" + query).json()
    assert [item["id"] for item in page["items"]] == expected and page["total"] == len(
        expected
    )


def test_lead_list_matches_what_the_assistant_lists(crm):
    from app.agent.tools.lead_tools import list_leads
    from app.repositories.employee_repository import EmployeeRepository
    from app.repositories.lead_repository import LeadRepository
    from app.services.lead_service import LeadService

    service = LeadService(
        LeadRepository(crm.db), EmployeeRepository(crm.db), crm.db.get(UserModel, AGENT)
    )
    result = list_leads(service, limit=500)
    assert [item["lead_id"] for item in result["items"]] == [2, 1] and result[
        "limit"
    ] == 50
    assert result["items"][1]["assigned_employee"] == "Sara Ali"
    with pytest.raises(ValueError):
        list_leads(service, status="hot")


@pytest.mark.parametrize(
    "user, arguments, expected",
    [
        (ADMIN, {"employee_name": "Sara Ali"}, [1]),
        (ADMIN, {"employee_name": "omar zed", "status": "new"}, [2]),
        (AGENT, {"employee_name": "Omar Zed"}, [2]),
        (LONE_AGENT, {"employee_name": "Omar Zed"}, []),
        (ADMIN, {"employee_id": 8}, [3, 2]),
        (ADMIN, {"unassigned": True}, [4]),
        (ADMIN, {"unassigned": True, "status": "new"}, []),
        (AGENT, {"unassigned": True}, []),
        (AGENT, {"search": "كريتد"}, [2]),
        (LONE_AGENT, {"search": "كريتد"}, []),
        (ADMIN, {"search": "كريتد"}, [2]),
        (ADMIN, {"search": "نايل فودز"}, [1]),
        (ADMIN, {"search": "كريتد", "status": "qualified"}, []),
        (ADMIN, {"search": "خالد"}, []),
    ],
)
def test_assistant_lists_leads_without_an_employee_and_names_in_the_other_alphabet(
    crm, user, arguments, expected
):
    from app.agent.tools.lead_tools import list_leads
    from app.repositories.employee_repository import EmployeeRepository
    from app.repositories.lead_repository import LeadRepository
    from app.services.lead_service import LeadAssigneeNotFoundError, LeadService

    crm.db.get(LeadModel, 1).company_name = "Nile Foods"
    crm.db.commit()
    service = LeadService(
        LeadRepository(crm.db), EmployeeRepository(crm.db), crm.db.get(UserModel, user)
    )
    result = list_leads(service, **arguments)
    assert [item["lead_id"] for item in result["items"]] == expected and result[
        "total"
    ] == len(expected)
    with pytest.raises(LeadAssigneeNotFoundError):
        list_leads(service, employee_name="Nobody")


@pytest.mark.parametrize(
    "message, tool, arguments, expected",
    [
        (
            "Which qualified leads have no employee assigned?",
            "list_leads",
            {"status": "qualified", "employee_id": None},
            {"status": "qualified", "unassigned": True},
        ),
        (
            "مين العملاء المؤهلين اللي مالهمش موظف؟",
            "list_leads",
            {"status": "qualified", "search": "موظف"},
            {"status": "qualified", "unassigned": True},
        ),
        (
            "Which leads have no employee?",
            "list_leads",
            {"status": "qualified"},
            {"unassigned": True},
        ),
        (
            "كام عميل من غير موظف؟",
            "analyze_crm",
            {"question": "x"},
            {"unassigned": True},
        ),
        (
            "show unassigned leads from Nile Foods",
            "list_leads",
            {"status": "unassigned", "search": "Nile Foods"},
            {"search": "Nile Foods", "unassigned": True},
        ),
        ("العملاء اللي لسه ما اتعيّنلهمش حد", "list_leads", {}, {"unassigned": True}),
        (
            "Show my qualified leads",
            "list_leads",
            {"status": "qualified"},
            {"status": "qualified"},
        ),
        (
            "كام صفقة من غير مندوب؟",
            "analyze_crm",
            {},
            {"question": "كام صفقة من غير مندوب؟"},
        ),
    ],
)
def test_question_about_leads_without_an_employee_uses_the_filter(
    message, tool, arguments, expected
):
    from app.agent.context import AgentUserContext
    from app.agent.crm_agent import AgentDecision, CRMAgent

    agent = CRMAgent(
        None, None, AgentUserContext(user_id=1, role="admin", employee_id=None)
    )
    decision = agent._sanitize_decision(
        AgentDecision(action="tool", tool_name=tool, arguments=arguments), message
    )
    assert decision.arguments == expected and decision.tool_name == (
        "list_leads" if "unassigned" in expected else tool
    )


def test_lead_pages_need_permission_and_login(crm):
    assert crm(EMPLOYEE, "GET", "/leads").status_code == 403
    assert crm(EMPLOYEE, "POST", "/leads", full_name="X", phone="1").status_code == 403
    assert crm.client.get("/leads").status_code == 401


def test_create_lead_validates_and_refuses_duplicates(crm):
    assert (
        crm(AGENT, "POST", "/leads", full_name="New", email=" New@X.test ").status_code
        == 201
    )
    assert (
        crm(AGENT, "POST", "/leads", full_name="Again", email="new@x.test").status_code
        == 409
    )
    assert crm(AGENT, "POST", "/leads", full_name="No contact").status_code == 400


def test_status_change_follows_the_rules_and_records_the_contact(crm):
    assert crm(AGENT, "POST", "/leads/3/status", status="qualified").status_code == 403
    assert crm(AGENT, "POST", "/leads/2/status", status="qualified").status_code == 409
    assert crm(AGENT, "POST", "/leads/2/status", status="converted").status_code == 422
    assert crm(AGENT, "GET", "/leads").json()["items"][0]["next_statuses"] == [
        "contacted"
    ]
    assert (
        crm(AGENT, "POST", "/leads/2/status", status="contacted").json()["status"]
        == "contacted"
    )
    assert (
        crm.db.get(LeadModel, 2).last_contacted_at is not None
        and crm.db.get(LeadModel, 2).next_follow_up_at is None
    )


def test_assignment_by_name_or_automatic(crm):
    assert (
        crm(AGENT, "POST", "/leads/1/assign", employee_name="Omar Zed").status_code
        == 403
    )
    assert (
        crm(MANAGER, "POST", "/leads/1/assign", employee_name="Nobody").status_code
        == 404
    )
    assert (
        crm(MANAGER, "POST", "/leads/1/assign", employee_name="Left").status_code == 409
    )
    assert (
        crm(MANAGER, "POST", "/leads/1/assign", employee_name="Omar Zed").json()[
            "assigned_employee_id"
        ]
        == 8
    )
    assert (
        crm(MANAGER, "POST", "/leads/4/assign", employee_name=None).json()[
            "assigned_employee_id"
        ]
        == 7
    )  # least busy


def test_scheduled_follow_up_reaches_the_daily_workflow(crm, monkeypatch):
    from app.repositories.lead_repository import LeadRepository

    soon = datetime.now(timezone.utc) + timedelta(hours=1)
    assert (
        crm(AGENT, "POST", "/leads/1/follow-up", at=soon.isoformat()).status_code == 200
    )
    due = LeadRepository(crm.db).list_due_follow_ups(now=soon + timedelta(minutes=1))
    assert [lead.id for lead in due] == [1]
    assert (
        crm(AGENT, "POST", "/leads/1/follow-up", at=None).json()["next_follow_up_at"]
        is None
    )
    assert (
        crm(AGENT, "POST", "/leads/3/follow-up", at=soon.isoformat()).status_code == 403
    )
    assert (
        crm(AGENT, "POST", "/leads/2/follow-up", at=soon.isoformat()).status_code == 400
    )  # no email address
    assert (
        crm(AGENT, "POST", "/leads/1/follow-up", at="2020-01-01T00:00:00Z").status_code
        == 400
    )
    # Leads older than the automation cut-off are skipped by the workflow, so the page must not promise a draft.
    monkeypatch.setenv("AUTOMATION_RECORDS_NOT_BEFORE", "2999-01-01T00:00:00Z")
    assert (
        crm(AGENT, "POST", "/leads/1/follow-up", at=soon.isoformat()).status_code == 400
    )


def test_only_administrators_manage_accounts(crm):
    for user in (MANAGER, AGENT, EMPLOYEE):
        assert crm(user, "GET", "/users").status_code == 403
        assert (
            crm(
                user,
                "POST",
                "/users",
                email="n@x.test",
                password=PASSWORD,
                role="admin",
            ).status_code
            == 403
        )
        assert crm(user, "POST", "/users/1/active", is_active=False).status_code == 403
        assert (
            crm(
                user, "POST", "/users/1/password", password="another pass 2"
            ).status_code
            == 403
        )
    assert crm(MANAGER, "GET", "/employees").json()["total"] == 2
    assert crm(AGENT, "GET", "/employees").status_code == 403
    assert "password" not in crm(ADMIN, "GET", "/users").text


@pytest.mark.parametrize(
    "body, status",
    [
        ({"role": "sales_agent", "employee_id": 8}, 201),
        ({"role": "sales_agent"}, 400),
        ({"role": "sales_agent", "employee_id": 7}, 409),
        ({"role": "sales_agent", "employee_id": 9}, 400),
        ({"role": "owner"}, 422),
        ({"role": "employee", "email": "1@EXAMPLE.test"}, 409),
        ({"role": "employee", "email": "nope"}, 400),
        ({"role": "employee", "password": "short"}, 400),
        ({"role": "employee", "password": "aaaaaaaaaaaa"}, 400),
    ],
)
def test_new_accounts_are_checked(crm, body, status):
    assert (
        crm(
            ADMIN,
            "POST",
            "/users",
            **{"email": "new@example.test", "password": PASSWORD, **body},
        ).status_code
        == status
    )


def test_new_account_can_sign_in_until_it_is_disabled(crm):
    crm(
        ADMIN,
        "POST",
        "/users",
        email="New@Example.test",
        password=PASSWORD,
        role="sales_agent",
        employee_id=8,
    )
    login = lambda: crm.client.post(
        "/auth/login", json={"email": "new@example.test", "password": PASSWORD}
    )
    token = {"Authorization": "Bearer " + login().json()["access_token"]}
    user_id = crm.client.get("/auth/me", headers=token).json()["id"]
    assert (
        crm(ADMIN, "POST", f"/users/{user_id}/active", is_active=False).status_code
        == 200
    )
    assert (
        login().status_code == 403
        and crm.client.get("/leads", headers=token).status_code == 403
    )


def test_administrators_cannot_lock_themselves_out(crm):
    assert crm(ADMIN, "POST", "/users/1/active", is_active=False).status_code == 400
    assert (
        crm(ADMIN, "POST", "/users/1/password", password="another pass 2").status_code
        == 400
    )
    assert crm(ADMIN, "POST", "/users/99/active", is_active=False).status_code == 404


def test_password_change_ends_other_sessions_and_keeps_this_one(crm):
    login = lambda password: crm.client.post(
        "/auth/login", json={"email": "2@example.test", "password": password}
    )
    old = {"Authorization": "Bearer " + login(PASSWORD).json()["access_token"]}
    change = lambda current, new: crm.client.post(
        "/auth/password",
        headers=old,
        json={"current_password": current, "new_password": new},
    )
    assert (
        change("wrong", "another pass 2").status_code == 400
        and change(PASSWORD, PASSWORD).status_code == 400
    )
    fresh = {
        "Authorization": "Bearer "
        + change(PASSWORD, "another pass 2").json()["access_token"]
    }
    assert crm.client.get("/auth/me", headers=old).status_code == 401
    assert crm.client.get("/auth/me", headers=fresh).status_code == 200
    assert (
        login(PASSWORD).status_code == 401
        and login("another pass 2").status_code == 200
    )
    crm(ADMIN, "POST", "/users/2/password", password="third passphrase")
    assert crm.client.get("/auth/me", headers=fresh).status_code == 401


def test_token_without_a_password_mark_is_refused(crm):
    import jwt
    from app.security import tokens

    token = jwt.encode(
        {"sub": "1", "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        tokens.JWT_SECRET_KEY,
        algorithm=tokens.JWT_ALGORITHM,
    )
    assert (
        crm.client.get(
            "/auth/me", headers={"Authorization": "Bearer " + token}
        ).status_code
        == 401
    )


@pytest.mark.parametrize(
    "message, given, tool, expected",
    [
        (
            "مين العملاء اللي اتحولوا لصفقات؟",
            {"deal_stage": "Won"},
            "list_leads",
            {"status": "converted"},
        ),
        (
            "دورلي على عميل من شركة Nile Foods",
            {"account": "Nile Foods"},
            "list_leads",
            {"search": "Nile Foods"},
        ),
        (
            "show me my deals",
            {"deal_stage": "Won", "limit": 20},
            "search_opportunities",
            {"limit": 20},
        ),
        (
            "show me my won deals",
            {"deal_stage": "Won"},
            "search_opportunities",
            {"deal_stage": "Won"},
        ),
        (
            "الصفقات اللي خسرناها",
            {"deal_stage": "Lost"},
            "search_opportunities",
            {"deal_stage": "Lost"},
        ),
        (
            "صفقات العميل Cancity",
            {"account": "Cancity"},
            "search_opportunities",
            {"account": "Cancity"},
        ),
    ],
)
def test_people_and_deals_are_not_mixed_up(message, given, tool, expected):
    from app.agent.context import AgentUserContext
    from app.agent.crm_agent import AgentDecision, CRMAgent

    agent = CRMAgent(
        None, None, AgentUserContext(user_id=1, role="admin", employee_id=None)
    )
    decision = agent._sanitize_decision(
        AgentDecision(action="tool", tool_name="search_opportunities", arguments=given),
        message,
    )
    assert (decision.tool_name, decision.arguments) == (tool, expected)


def test_planner_gets_room_for_its_instructions(monkeypatch):
    from unittest.mock import Mock
    from app.agent import ollama_client

    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.test")
    post = Mock(return_value=Mock(json=lambda: {"message": {"content": "ok"}}))
    monkeypatch.setattr(ollama_client.httpx, "post", post)
    ollama_client.OllamaClient().chat([], format="json")
    assert post.call_args.kwargs["json"]["options"] == {
        "num_ctx": 8192,
        "temperature": 0,
    }
    ollama_client.OllamaClient().chat([])
    assert post.call_args.kwargs["json"]["options"] == {"num_ctx": 8192}
