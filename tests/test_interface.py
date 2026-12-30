from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.model_registry  # noqa: F401
from app.database import Base, get_db
from app.main import app
from app.models.employee import EmployeeModel
from app.models.lead import LeadModel
from app.models.outbound_email import OutboundEmailModel, OutboundEmailStatus
from app.models.user import UserModel, UserRole
from app.security.auth_dependencies import get_current_user


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    # Appointments use a PostgreSQL-only constraint and are not needed here.
    Base.metadata.create_all(
        engine,
        tables=[t for t in Base.metadata.sorted_tables if t.name != "appointments"],
    )
    db = sessionmaker(engine, expire_on_commit=False)()
    db.add_all(
        [
            EmployeeModel(id=7, name="Mine", role="Sales"),
            EmployeeModel(id=8, name="Other", role="Sales"),
        ]
    )
    db.add_all(
        [
            UserModel(
                id=i,
                email=f"{i}@example.test",
                password_hash="x",
                role=role,
                employee_id=employee,
            )
            for i, role, employee in (
                (1, UserRole.ADMIN, None),
                (2, UserRole.SALES_AGENT, 7),
                (3, UserRole.SALES_AGENT, None),
                (4, UserRole.EMPLOYEE, None),
            )
        ]
    )
    db.flush()
    db.add_all(
        [
            LeadModel(
                id=1, full_name="Assigned", created_by_user_id=1, assigned_employee_id=7
            ),
            LeadModel(
                id=2, full_name="Created", created_by_user_id=2, assigned_employee_id=8
            ),
            LeadModel(
                id=3, full_name="Foreign", created_by_user_id=1, assigned_employee_id=8
            ),
            LeadModel(id=4, full_name="Unassigned", created_by_user_id=1),
        ]
    )
    db.flush()
    pending, sent = OutboundEmailStatus.PENDING_APPROVAL, OutboundEmailStatus.SENT
    for i, lead, status, archived in (
        (1, 1, pending, False),
        (2, 2, pending, False),
        (3, 3, pending, False),
        (4, 1, sent, False),
        (5, 1, pending, True),
        (6, 4, pending, False),
    ):
        db.add(
            OutboundEmailModel(
                id=i,
                lead_id=lead,
                recipient_email="a@example.test",
                subject="s",
                body="b",
                status=status,
                created_by_user_id=1,
                automation_archived_at=datetime.now(timezone.utc) if archived else None,
            )
        )
    db.commit()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as test_client:

        def as_user(user_id):
            app.dependency_overrides[get_current_user] = lambda: db.get(
                UserModel, user_id
            )
            return test_client

        yield as_user
    app.dependency_overrides.clear()
    db.close()


@pytest.mark.parametrize(
    "user, query, expected",
    [
        (1, "", [6, 4, 3, 2, 1]),
        (1, "?status=pending_approval", [6, 3, 2, 1]),
        (1, "?include_archived=true", [6, 5, 4, 3, 2, 1]),
        (2, "", [4, 2, 1]),
        (3, "", []),
    ],
)
def test_email_list_follows_lead_access(client, user, query, expected):
    page = client(user).get("/emails" + query).json()
    assert [item["id"] for item in page["items"]] == expected
    assert page["total"] == len(expected)
    # The list and the single-email endpoint must agree about access.
    allowed = {
        i for i in range(1, 7) if client(user).get(f"/emails/{i}").status_code == 200
    }
    assert set(expected) <= allowed
    assert allowed == {
        item["id"]
        for item in client(user).get("/emails?include_archived=true").json()["items"]
    }


def test_email_list_paging_and_decision_flag(client):
    page = client(1).get("/emails?include_archived=true&limit=3&offset=1").json()
    assert [(item["id"], item["can_decide"]) for item in page["items"]] == [
        (5, False),
        (4, False),
        (3, True),
    ]
    assert page["total"] == 6 and page["items"][2]["lead_name"] == "Foreign"


def test_email_list_requires_permission(client):
    assert client(4).get("/emails").status_code == 403
    app.dependency_overrides.pop(get_current_user)
    assert TestClient(app).get("/emails").status_code in (401, 403)


def test_interface_is_served_with_a_strict_policy(client):
    page = client(1).get("/")
    assert page.url.path == "/ui/" and page.status_code == 200
    assert "script-src 'self';" in page.headers["content-security-policy"]
    script = client(1).get("/ui/app.js")
    assert script.status_code == 200 and "innerHTML" not in script.text
    assert client(1).get("/ui/../main.py").status_code == 404
