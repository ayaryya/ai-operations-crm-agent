"""Operations the pages offer: closing deals, converting leads, writing and editing email drafts, new employees."""

import asyncio
from datetime import date
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from app.models.account import AccountModel
from app.models.employee import EmployeeModel
from app.models.opportunity import OpportunityModel
from app.models.outbound_email import OutboundEmailModel
from app.models.product import ProductModel
from app.models.user import UserModel
from test_leads_and_users import (
    ADMIN,
    AGENT,
    EMPLOYEE,
    LONE_AGENT,
    MANAGER,
    PASSWORD,
    crm,
)  # noqa: F401


@pytest.fixture
def deals(crm):  # noqa: F811
    crm.db.add_all(
        [
            ProductModel(id=1, name="GTX Pro", sales_price=100),
            AccountModel(id=1, name="Nile Foods"),
        ]
    )
    crm.db.flush()
    crm.db.add_all(
        [
            OpportunityModel(
                external_id=name,
                employee_id=employee,
                product_id=1,
                account_id=account,
                deal_stage=stage,
                engage_date=engaged,
                close_date=closed,
                close_value=value,
            )
            for name, employee, account, stage, engaged, closed, value in (
                ("MINE1", 7, 1, "Prospecting", None, None, None),
                ("MINE2", 7, None, "Won", date(2026, 1, 2), date(2026, 2, 3), 50),
                ("OTHER", 8, None, "Engaging", date(2026, 1, 2), None, None),
            )
        ]
    )
    crm.db.commit()
    crm.deal = lambda name: crm.db.scalar(
        select(OpportunityModel).where(OpportunityModel.external_id == name)
    )
    return crm


def test_deals_are_newest_first_and_searchable(deals):
    names = lambda user, query: [
        item["external_id"]
        for item in deals(user, "GET", "/opportunities" + query).json()["items"]
    ]
    assert names(ADMIN, "") == ["OTHER", "MINE2", "MINE1"] and names(
        ADMIN, "?limit=1&offset=1"
    ) == ["MINE2"]
    assert (
        names(ADMIN, "?search=nile") == ["MINE1"]
        and names(ADMIN, "?search=omar") == ["OTHER"]
        and names(ADMIN, "?search=%25") == []
    )
    assert (
        names(AGENT, "?search=other") == []
        and deals(AGENT, "GET", "/opportunities?search=mine").json()["total"] == 2
    )


def test_won_deal_needs_a_value_and_is_dated(deals):
    stage = lambda **body: deals(AGENT, "POST", "/opportunities/MINE1/stage", **body)
    assert (
        stage(deal_stage="Won").status_code == 400
        and stage(deal_stage="Won", close_value=0).status_code == 400
    )
    assert stage(deal_stage="Prospecting").status_code == 422
    assert deals.deal("MINE1").deal_stage == "Prospecting"
    won = stage(deal_stage="Won", close_value=1250.5).json()
    assert (won["deal_stage"], won["close_value"], won["next_stages"]) == (
        "Won",
        1250.5,
        [],
    )
    assert won["close_date"] and won["engage_date"]
    assert stage(deal_stage="Lost").status_code == 409


def test_lost_deal_is_stored_like_the_existing_ones_and_only_managers_reopen(deals):
    from app.models.employee import EmployeeModel
    from app.models.user import UserModel

    assert deals(MANAGER, "GET", "/opportunities").json()["total"] == 0
    deals.db.get(UserModel, MANAGER).employee_id = 8
    deals.db.commit()
    assert (
        deals(
            MANAGER, "POST", "/opportunities/MINE2/stage", deal_stage="Engaging"
        ).status_code
        == 404
    )
    deals.db.get(EmployeeModel, 7).manager_id = 8
    deals.db.commit()
    assert (
        deals(MANAGER, "POST", "/opportunities/OTHER/stage", deal_stage="Lost").json()[
            "close_value"
        ]
        == 0
    )
    assert (
        deals(
            AGENT, "POST", "/opportunities/MINE2/stage", deal_stage="Engaging"
        ).status_code
        == 409
    )
    reopened = deals(
        MANAGER, "POST", "/opportunities/MINE2/stage", deal_stage="Engaging"
    ).json()
    assert (
        reopened["close_value"],
        reopened["close_date"],
        reopened["engage_date"],
    ) == (None, None, "2026-01-02")


def test_deals_of_other_agents_cannot_be_changed(deals):
    assert (
        deals(
            AGENT, "POST", "/opportunities/OTHER/stage", deal_stage="Lost"
        ).status_code
        == 404
    )
    assert (
        deals(
            LONE_AGENT, "POST", "/opportunities/MINE1/stage", deal_stage="Lost"
        ).status_code
        == 404
    )
    assert (
        deals(
            EMPLOYEE, "POST", "/opportunities/MINE1/stage", deal_stage="Lost"
        ).status_code
        == 403
    )
    assert deals(EMPLOYEE, "GET", "/opportunities/choices").status_code == 403


def test_lead_becomes_a_deal_with_a_known_or_new_company(deals):
    assert deals(AGENT, "GET", "/opportunities/choices").json() == {
        "products": ["GTX Pro"],
        "accounts": ["Nile Foods"],
    }
    flags = {
        item["id"]: (item["can_convert"], item["can_schedule"], item["can_email"])
        for item in deals(AGENT, "GET", "/leads").json()["items"]
    }
    assert flags == {2: (False, False, False), 1: (True, True, True)}
    convert = lambda user, lead, **body: deals(
        user, "POST", f"/leads/{lead}/convert", **body
    )
    assert convert(AGENT, 1, product_name="Nothing").status_code == 404
    assert (
        convert(AGENT, 1, product_name="GTX Pro", account_name="New Co").status_code
        == 404
    )
    assert convert(ADMIN, 4, product_name="GTX Pro").status_code == 409  # not assigned
    assert convert(LONE_AGENT, 1, product_name="GTX Pro").status_code == 403
    made = convert(
        AGENT, 1, product_name="GTX Pro", account_name=" New Co ", create_account=True
    )
    assert made.status_code == 201 and made.json()["deal_stage"] == "Prospecting"
    assert (
        deals(AGENT, "GET", "/opportunities").json()["items"][0]["account"] == "New Co"
    )
    assert convert(AGENT, 1, product_name="GTX Pro").status_code == 409
    assert deals.db.scalar(select(func.count()).select_from(AccountModel)) == 2


def test_failed_conversion_leaves_no_company_behind(deals, monkeypatch):
    from app.repositories.lead_repository import LeadRepository

    monkeypatch.setattr(
        LeadRepository,
        "mark_converted",
        lambda *_, **__: (_ for _ in ()).throw(RuntimeError("stop")),
    )
    assert (
        deals(
            AGENT,
            "POST",
            "/leads/1/convert",
            product_name="GTX Pro",
            account_name="Ghost",
            create_account=True,
        ).status_code
        == 500
    )
    assert deals.db.scalar(select(func.count()).select_from(AccountModel)) == 1
    assert deals.db.scalar(select(func.count()).select_from(OpportunityModel)) == 3


@pytest.fixture
def sent(monkeypatch):
    from app.integrations.n8n.client import N8NClient

    monkeypatch.setenv("N8N_SHARED_SECRET", "x")
    for key in (
        "N8N_APPOINTMENT_WEBHOOK_URL",
        "N8N_EMAIL_WEBHOOK_URL",
        "N8N_NOTIFICATION_WEBHOOK_URL",
    ):
        monkeypatch.setenv(key, "http://n8n.invalid")
    mock = AsyncMock()
    monkeypatch.setattr(N8NClient, "send_email_requested", mock)
    return mock


def test_draft_can_be_written_and_edited_but_is_not_sent(crm, sent):  # noqa: F811
    draft = crm(
        AGENT, "POST", "/emails", lead_id=1, subject=" Hello\nthere ", body=" Text "
    ).json()
    assert (
        draft["subject"],
        draft["body"],
        draft["status"],
        draft["recipient_email"],
    ) == ("Hello there", "Text", "pending_approval", "a@x.test")
    assert (
        crm(AGENT, "POST", "/emails", lead_id=3, subject="a", body="b").status_code
        == 403
    )
    assert (
        crm(AGENT, "POST", "/emails", lead_id=2, subject="a", body="b").status_code
        == 400
    )  # no address
    assert (
        crm(EMPLOYEE, "POST", "/emails", lead_id=1, subject="a", body="b").status_code
        == 403
    )
    edited = crm(
        AGENT, "POST", f"/emails/{draft['id']}/edit", subject="New", body="Better"
    )
    assert (
        edited.json()["body"] == "Better"
        and crm(
            LONE_AGENT, "POST", f"/emails/{draft['id']}/edit", subject="x", body="y"
        ).status_code
        == 403
    )
    assert (
        crm(
            AGENT, "POST", f"/emails/{draft['id']}/edit", subject="  ", body="y"
        ).status_code
        == 400
    )
    sent.assert_not_awaited()


def test_an_edit_the_approver_did_not_see_is_not_sent(crm, sent):  # noqa: F811
    draft = crm(
        AGENT, "POST", "/emails", lead_id=1, subject="First", body="First"
    ).json()
    url = f"/emails/{draft['id']}"
    newer = crm(AGENT, "POST", url + "/edit", subject="Second", body="Second").json()
    assert (
        crm(MANAGER, "POST", url + "/approve", version=draft["version"]).status_code
        == 409
    )
    sent.assert_not_awaited()
    assert (
        crm.db.get(OutboundEmailModel, draft["id"]).status.value == "pending_approval"
    )
    shown = crm(MANAGER, "GET", "/emails").json()["items"][0]
    assert shown["version"] == newer["version"] and shown["can_edit"]
    assert (
        crm(MANAGER, "POST", url + "/approve", version=shown["version"]).status_code
        == 200
    )
    sent.assert_awaited_once()
    assert (
        crm(AGENT, "POST", url + "/edit", subject="Late", body="Late").status_code
        == 409
    )
    assert crm.db.get(OutboundEmailModel, draft["id"]).subject == "Second"


def test_account_with_a_new_employee(crm):  # noqa: F811
    add = lambda **body: crm(
        ADMIN,
        "POST",
        "/users",
        **{
            "email": "new@example.test",
            "password": PASSWORD,
            "role": "sales_agent",
            **body,
        },
    )
    employees = lambda: crm.db.scalar(select(func.count()).select_from(EmployeeModel))
    assert (
        add(new_employee="sara  ali").status_code == 409
        and add(new_employee="Mona", employee_id=8).status_code == 400
    )
    assert (
        add(new_employee="Mona", email="1@example.test").status_code == 409
        and add(new_employee="Mona", password="short").status_code == 400
    )
    assert employees() == 3
    user = crm.db.get(UserModel, add(new_employee=" Mona  Adel ").json()["id"])
    employee = crm.db.get(EmployeeModel, user.employee_id)
    assert (employee.name, employee.role, employees()) == (
        "Mona Adel",
        "sales_agent",
        4,
    )
    assert (
        crm(
            MANAGER,
            "POST",
            "/users",
            email="z@x.test",
            password=PASSWORD,
            role="admin",
            new_employee="Z",
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "message, arguments, asks",
    [
        (
            "كسبنا الصفقة MINE1 بـ 5000",
            {"external_id": "MINE1", "deal_stage": "Won", "close_value": 5000},
            False,
        ),
        (
            "we won MINE1 for 5,000.50",
            {"external_id": "MINE1", "deal_stage": "Won", "close_value": 5000.5},
            False,
        ),
        ("خسرنا الصفقة mine1", {"external_id": "MINE1", "deal_stage": "Lost"}, False),
        (
            "كسبنا الصفقة MINE1",
            {"external_id": "MINE1", "deal_stage": "Won", "close_value": 9000},
            True,
        ),
        (
            "كسبنا الصفقة MINE1 بـ 5000",
            {"external_id": "MINE1", "deal_stage": "Won", "close_value": 50000},
            True,
        ),
        (
            "we won MINE1",
            {"external_id": "MINE1", "deal_stage": "Won", "close_value": 1},
            True,
        ),
        (
            "كسبنا صفقة النيل بـ 5000",
            {"external_id": "MINE1", "deal_stage": "Won", "close_value": 5000},
            True,
        ),
    ],
)
def test_assistant_asks_when_the_deal_or_its_value_was_not_given(
    message, arguments, asks
):
    from app.agent.memory import needs_confirmation

    assert (
        needs_confirmation("update_opportunity_stage", arguments, message, None) is asks
    )


def test_assistant_search_accepts_a_name_given_as_the_wrong_field(deals):
    from app.agent.context import AgentUserContext
    from app.agent.crm_agent import AgentDecision, CRMAgent
    from app.agent.tools.opportunity_tools import search_opportunities
    from app.repositories.opportunity_repository import OpportunityRepository
    from app.services.opportunity_service import OpportunityService

    service = OpportunityService(
        OpportunityRepository(deals.db), deals.db.get(UserModel, ADMIN)
    )
    names = lambda **arguments: [
        item["external_id"]
        for item in search_opportunities(service, **arguments)["items"]
    ]
    assert (
        names(product="Nile") == ["MINE1"]
        and names(account="Nile") == ["MINE1"]
        and names(product="Nothing") == []
    )
    assert names(account="GTX", deal_stage="Won") == ["MINE2"]
    agent = CRMAgent(
        None, None, AgentUserContext(user_id=1, role="admin", employee_id=None)
    )
    decision = AgentDecision(
        action="tool",
        tool_name="list_leads",
        arguments={"company_name": "Nile Foods", "status": "new"},
    )
    assert agent._sanitize_decision(decision, "x").arguments == {
        "status": "new",
        "search": "Nile Foods",
    }


def test_assistant_closes_a_deal_through_the_same_rules(deals):
    from app.agent.crm_tool_executor import CRMToolExecutor
    from app.repositories.opportunity_repository import OpportunityRepository
    from app.services.opportunity_service import OpportunityService

    user = deals.db.get(UserModel, AGENT)
    tools = CRMToolExecutor(
        OpportunityService(OpportunityRepository(deals.db), user),
        None,
        None,
        None,
        None,
        None,
        user,
        None,
    )
    run = lambda **arguments: asyncio.run(
        tools.execute("update_opportunity_stage", arguments)
    )
    assert (
        run(external_id="OTHER", deal_stage="Lost")["error"]["code"]
        == "opportunity_not_found"
    )
    assert (
        run(external_id="MINE1", deal_stage="Won")["error"]["code"] == "invalid_value"
    )
    assert (
        run(external_id="MINE1", deal_stage="won", close_value="5,000")["data"][
            "close_value"
        ]
        == 5000
    )
    assert (
        run(external_id="MINE1", deal_stage="Lost")["error"]["code"]
        == "opportunity_not_changed"
    )
