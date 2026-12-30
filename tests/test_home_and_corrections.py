"""The home page numbers, corrections to leads, employees who leave, and new products."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.ext.compiler import compiles

from app.config import start_of_today
from app.models.appointment import (
    AppointmentModel,
    AppointmentStatus,
    CalendarSyncStatus,
)
from app.models.employee import EmployeeModel
from app.models.lead import LeadModel, LeadStatus
from app.models.opportunity import OpportunityModel
from app.models.outbound_email import OutboundEmailModel, OutboundEmailStatus
from app.models.product import ProductModel
from test_leads_and_users import (
    ADMIN,
    AGENT,
    EMPLOYEE,
    LONE_AGENT,
    MANAGER,
    PASSWORD,
    crm,
)  # noqa: F401

NOW = datetime.now(timezone.utc)


@compiles(ExcludeConstraint, "sqlite")
def without_overlap_rule(*_, **__):
    return "CHECK (1 = 1)"  # Overlaps are a PostgreSQL rule, covered by the integration tests.


@pytest.fixture
def office(crm):  # noqa: F811
    db = crm.db
    AppointmentModel.__table__.create(db.get_bind())
    db.get(LeadModel, 1).next_follow_up_at = NOW - timedelta(days=1)
    db.add(ProductModel(id=1, name="GTX", sales_price=1))
    db.flush()
    midday, synced, failed = (
        start_of_today() + timedelta(hours=12),
        CalendarSyncStatus.SYNCED,
        CalendarSyncStatus.FAILED,
    )
    for employee, lead, start, sync, archived in (
        (7, 1, midday, synced, None),
        (8, 3, midday, synced, None),
        (7, 1, NOW - timedelta(days=9), failed, None),
        (7, 1, NOW - timedelta(days=8), synced, NOW),
        (7, 1, NOW + timedelta(days=9), synced, None),
    ):
        db.add(
            AppointmentModel(
                employee_id=employee,
                lead_id=lead,
                scheduled_start=start,
                scheduled_end=start + timedelta(hours=1),
                status=AppointmentStatus.SCHEDULED,
                created_by_user_id=ADMIN,
                calendar_sync_status=sync,
                automation_archived_at=archived,
            )
        )
    for lead, status, archived in (
        (1, "PENDING_APPROVAL", None),
        (3, "PENDING_APPROVAL", None),
        (1, "PENDING_APPROVAL", NOW),
        (1, "FAILED", None),
        (3, "SENT", None),
    ):
        db.add(
            OutboundEmailModel(
                lead_id=lead,
                recipient_email="old@x.test",
                subject="s",
                body="b",
                status=OutboundEmailStatus[status],
                created_by_user_id=ADMIN,
                automation_archived_at=archived,
            )
        )
    month = start_of_today().date().replace(day=1)
    for name, employee, stage, closed, value in (
        ("A", 7, "Won", month, 100),
        ("B", 8, "Won", month, 50.5),
        ("C", 7, "Lost", month, 0),
        ("D", 7, "Won", month - timedelta(days=1), 999),
        ("E", 7, "Engaging", None, None),
    ):
        db.add(
            OpportunityModel(
                external_id=name,
                employee_id=employee,
                product_id=1,
                deal_stage=stage,
                close_date=closed,
                close_value=value,
            )
        )
    db.commit()
    return crm


def test_home_counts_match_the_pages_they_open(office):
    data = office(ADMIN, "GET", "/dashboard").json()
    counts = data["counts"]
    assert (
        counts["pending_emails"],
        counts["failed_emails"],
        counts["calendar_problems"],
        counts["new_leads"],
        counts["due_follow_ups"],
        counts["unassigned_leads"],
    ) == (2, 1, 1, 1, 1, 1)
    for name, path in (
        ("pending_emails", "/emails?status=pending_approval"),
        ("failed_emails", "/emails?status=failed"),
        ("new_leads", "/leads?status=new"),
        ("due_follow_ups", "/leads?only=due"),
        ("unassigned_leads", "/leads?only=unassigned"),
    ):
        assert office(ADMIN, "GET", path).json()["total"] == counts[name], name
    assert len(data["today"]) == 2 and data["deals"] == {
        "open": 1,
        "won_this_month": 2,
        "won_value_this_month": 150.5,
        "lost_this_month": 1,
    }


def test_home_shows_agents_only_their_own_records(office):
    data = office(AGENT, "GET", "/dashboard").json()
    assert (
        data["counts"]["pending_emails"] == 1
        and "unassigned_leads" not in data["counts"]
    )
    assert [item["lead_name"] for item in data["today"]] == ["Assigned"]
    assert data["deals"] == {
        "open": 1,
        "won_this_month": 1,
        "won_value_this_month": 100,
        "lost_this_month": 1,
    }
    nothing = office(LONE_AGENT, "GET", "/dashboard").json()
    assert (
        not any(nothing["counts"].values())
        and nothing["today"] == []
        and not any(nothing["deals"].values())
    )
    assert office(EMPLOYEE, "GET", "/dashboard").status_code == 403


def test_archived_appointments_can_be_left_out(office):
    count = lambda query: office(ADMIN, "GET", "/appointments" + query).json()["count"]
    assert count("") == 5 and count("?include_archived=false") == 4


def test_lead_data_can_be_corrected(crm):  # noqa: F811
    edit = lambda user, lead, **body: crm(user, "POST", f"/leads/{lead}/edit", **body)
    assert (
        edit(AGENT, 1, email=" Fixed@X.test ", phone="010 02", notes="").status_code
        == 200
    )
    lead = crm.db.get(LeadModel, 1)
    assert (lead.email, lead.phone, lead.notes, lead.full_name, lead.company_name) == (
        "fixed@x.test",
        "01002",
        None,
        "Assigned",
        "Nile_Foods",
    )
    assert (
        edit(AGENT, 3, full_name="No").status_code == 403
        and edit(EMPLOYEE, 1, full_name="No").status_code == 403
        and edit(ADMIN, 99, full_name="No").status_code == 404
    )
    assert (
        edit(AGENT, 1, email="F@x.test").status_code == 409
        and edit(AGENT, 1, email="fixed@x.test").status_code == 200
    )
    assert (
        edit(AGENT, 1, email="not an address").status_code == 400
        and edit(AGENT, 1, full_name="  ").status_code == 400
    )
    assert edit(AGENT, 2, phone=None).status_code == 400  # its only contact
    assert (
        crm(AGENT, "POST", "/leads", full_name="X", email="bad address").status_code
        == 400
    )


def test_corrected_address_also_moves_waiting_drafts(office):
    drafts = lambda: {
        (row.status.value, row.automation_archived_at is not None): row.recipient_email
        for row in office.db.scalars(
            select(OutboundEmailModel)
            .where(OutboundEmailModel.lead_id == 1)
            .execution_options(populate_existing=True)
        )
    }
    before = office(ADMIN, "GET", "/emails?status=pending_approval").json()["items"][-1]
    assert before["lead_name"] == "Assigned"
    assert (
        office(ADMIN, "POST", "/leads/1/edit", email=None, phone="1").status_code == 400
    )  # a draft still waits
    assert (
        office(ADMIN, "POST", "/leads/1/edit", email="right@x.test").status_code == 200
    )
    assert drafts() == {
        ("pending_approval", False): "right@x.test",
        ("pending_approval", True): "old@x.test",
        ("failed", False): "old@x.test",
    }
    assert (
        office(
            ADMIN, "POST", f"/emails/{before['id']}/approve", version=before["version"]
        ).status_code
        == 409
    )
    office(ADMIN, "POST", f"/emails/{before['id']}/reject")
    assert (
        office(ADMIN, "POST", "/leads/1/edit", email=None, phone="1").status_code == 200
    )
    assert office.db.get(LeadModel, 1).next_follow_up_at is None


def test_qualified_lead_can_be_dropped_and_reopened(crm):  # noqa: F811
    lead = crm.db.get(LeadModel, 1)
    lead.next_follow_up_at = NOW
    move = lambda status: (
        crm(AGENT, "POST", "/leads/1/status", status=status).status_code
    )
    assert move("contacted") == 409 and move("disqualified") == 200
    assert lead.next_follow_up_at is None and move("qualified") == 409
    assert (
        move("contacted") == 200
        and lead.last_contacted_at is None
        and lead.status == LeadStatus.CONTACTED
    )
    assert move("qualified") == 200 and lead.assigned_employee_id == 7


def test_employee_who_left_gets_no_new_leads(office):
    rows = {
        row["name"]: row
        for row in office(ADMIN, "GET", "/employees/all").json()["items"]
    }
    assert (
        rows["Sara Ali"]["open_leads"],
        rows["Sara Ali"]["upcoming_appointments"] >= 1,
        rows["Sara Ali"]["account"],
        rows["Left"]["is_active"],
    ) == (1, True, "2@example.test", False)
    assert (
        office(MANAGER, "GET", "/employees/all").status_code == 403
        and office(MANAGER, "POST", "/employees/7/active", is_active=False).status_code
        == 403
    )
    assert (
        office(ADMIN, "POST", "/employees/99/active", is_active=False).status_code
        == 404
    )
    assert (
        office(ADMIN, "POST", "/employees/7/active", is_active=False).status_code == 200
    )
    assert (
        office(MANAGER, "POST", "/leads/4/assign", employee_name=None).json()[
            "assigned_employee_id"
        ]
        == 8
    )
    assert (
        office(ADMIN, "POST", "/employees/7/active", is_active=True).status_code == 200
        and office.db.get(EmployeeModel, 7).is_active
    )


def test_only_administrators_add_products(office):
    add = lambda user, **body: (
        office(user, "POST", "/opportunities/products", **body).status_code
    )
    assert add(MANAGER, name="New", sales_price="5") == 403
    assert (
        add(ADMIN, name=" New  One ", sales_price="5.50") == 201
        and add(ADMIN, name="new one", sales_price="5") == 409
    )
    assert (
        add(ADMIN, name="Free", sales_price="0") == 422
        and add(ADMIN, name=" ", sales_price="1") == 400
    )
    assert (
        "New One" in office(AGENT, "GET", "/opportunities/choices").json()["products"]
    )


def test_only_unsent_emails_can_be_written_again(office):
    flags = {
        (item["status"], item["can_rewrite"])
        for item in office(ADMIN, "GET", "/emails").json()["items"]
    }
    assert flags == {("pending_approval", False), ("failed", True), ("sent", False)}


def test_dashboard_manager_team_and_old_followups(office, monkeypatch):
    from app.models.user import UserModel

    def home():
        return office(MANAGER, "GET", "/dashboard").json()

    assert home()["deals"]["won_this_month"] == 0
    office.db.get(UserModel, MANAGER).employee_id = 8
    office.db.commit()
    assert home()["deals"]["won_this_month"] == 1
    office.db.get(EmployeeModel, 7).manager_id = 8
    office.db.commit()
    assert home()["deals"]["won_this_month"] == 2
    monkeypatch.setenv(
        "AUTOMATION_RECORDS_NOT_BEFORE", (NOW + timedelta(days=1)).isoformat()
    )
    assert home()["counts"]["due_follow_ups"] == 0
