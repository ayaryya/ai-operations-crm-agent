import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, create_autospec

import pytest

from app.agent.context import AgentUserContext
from app.agent.crm_agent import CRMAgent
from app.agent.crm_tool_executor import CRMToolExecutor
from app.agent.memory import ConversationTurn
from app.agent.name_sounds import sounds_alike
from app.agent.record_lookup import (
    bare_numbers,
    match_names,
    picked_choice,
    words_of,
    written_ids,
)
from app.models.appointment import (
    AppointmentModel,
    AppointmentStatus,
    CalendarSyncStatus,
)
from app.models.lead import LeadStatus
from app.models.user import UserModel
from app.repositories.employee_repository import EmployeeRepository
from app.repositories.lead_repository import LeadRepository
from app.services.appointment_service import (
    AppointmentPermissionDeniedError,
    AppointmentService,
)
from app.services.lead_service import LeadService
from test_leads_and_users import ADMIN, AGENT, EMPLOYEE, LONE_AGENT, crm  # noqa: F401


def lead(number, name, status=LeadStatus.QUALIFIED, company=None):
    return SimpleNamespace(
        id=number, full_name=name, company_name=company, status=status
    )


LEADS = [
    lead(1, "Victor Lang"),
    lead(3, "Rollback Test"),
    lead(5, "Owen Park"),
    lead(8, "Grace Kim", company="Harbor, Inc"),
    lead(11, "Julia Stone", LeadStatus.NEW),
    lead(12, "Owen Miles"),
    lead(20, "منى عادل"),
    lead(21, "أحمد علي"),
    lead(22, "أحمد علي حسن"),
]
SOON = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=3)


def visit(number, lead_id, name, start=SOON):
    return {
        "appointment_id": number,
        "lead_name": name,
        "lead_id": lead_id,
        "status": "scheduled",
        "scheduled_start": start.isoformat(),
        "scheduled_end": (start + timedelta(minutes=30)).isoformat(),
    }


class Tools(CRMToolExecutor):
    """The real lookups over fixed records, and an execute that only remembers what it was asked."""

    def __init__(self, leads=LEADS, visits=()):
        employees = [
            SimpleNamespace(id=number, name=name)
            for number, name in ((2, "Priya Nair"), (4, "Grace Stone"))
        ]
        self.lead_service = SimpleNamespace(
            list_names=lambda: list(leads),
            employee_repository=SimpleNamespace(
                list_active_sales_agents=lambda: employees,
                list_everyone=lambda: [
                    *employees,
                    SimpleNamespace(id=9, name="Tom Becker"),
                    SimpleNamespace(id=10, name="Tom Ford"),
                ],
            ),
        )
        self.visits = visits
        self.execute = AsyncMock(return_value={"ok": True, "data": {"id": 1}})

    def appointments_of(self, lead_ids, past):
        now = datetime.now(timezone.utc)
        return [
            item
            for item in self.visits
            if item["lead_id"] in lead_ids
            and (datetime.fromisoformat(item["scheduled_start"]) <= now) == past
        ]


def tool(name, **arguments):
    return {"action": "tool", "tool_name": name, "arguments": arguments}


def ask(message, *replies, history=None, **records):
    llm = Mock()
    llm.chat.side_effect = [
        reply if isinstance(reply, str) else json.dumps(reply) for reply in replies
    ]
    tools = Tools(**records)
    result = asyncio.run(
        CRMAgent(
            llm, tools, AgentUserContext(user_id=1, role="admin", employee_id=None)
        ).run(message, history)
    )
    return result, tools.execute


@pytest.mark.parametrize(
    "message, reply, lead_id, name",
    [
        (
            "Book Owen Park tomorrow at 3 pm for 30 minutes",
            tool(
                "schedule_appointment",
                lead_id=1,
                scheduled_start="2027-01-05T15:00:00",
                scheduled_end="2027-01-05T15:30:00",
            ),
            5,
            "Owen Park",
        ),
        (
            "Mark Julia Stone as contacted",
            tool("mark_lead_contacted", lead_id=123),
            11,
            "Julia Stone",
        ),
        (
            "احجز ميعاد مع Grace Kim يوم 2027-01-05 الساعة 1 الضهر",
            tool(
                "schedule_appointment",
                lead_id=1,
                scheduled_start="2027-01-05T13:00:00",
                scheduled_end="2027-01-05T13:30:00",
            ),
            8,
            "Grace Kim",
        ),
        ("أهّل منى عادل", tool("qualify_lead", lead_id=7), 20, "منى عادل"),
        ("استبعد احمد على", tool("disqualify_lead", lead_id=3), 21, "أحمد علي"),
        (
            "استبعد أحمد علي حسن",
            tool("disqualify_lead", lead_id=21),
            22,
            "أحمد علي حسن",
        ),
        (
            "ابعت ايميل لمنى",
            tool("prepare_lead_email", lead_id=2, subject="s", body="b"),
            20,
            "منى عادل",
        ),
        ("qualify grace", tool("qualify_lead"), 8, "Grace Kim"),
        (
            "Assign Victor Lang to Grace Stone",
            tool("assign_lead", lead_id=11, employee_name="Grace Stone"),
            1,
            "Victor Lang",
        ),
    ],
)
def test_name_gives_the_right_lead_and_is_shown_before_anything_changes(
    message, reply, lead_id, name
):
    result, execute = ask(message, reply)
    execute.assert_not_awaited()
    assert result["confirmation"]["arguments"]["lead_id"] == lead_id
    assert name in result["answer"] and f"lead_id={lead_id}" in result["references"]


@pytest.mark.parametrize(
    "message, reply",
    [
        ("Mark Zoe Quinn as contacted", tool("mark_lead_contacted", lead_id=5)),
        (
            "احجز مع خالد بكرة الساعة 5",
            tool(
                "schedule_appointment",
                lead_id=5,
                scheduled_start="2027-01-05T17:00:00",
                scheduled_end="2027-01-05T17:30:00",
            ),
        ),
        (
            "Book a client on 5 March for 1 hour",
            tool("schedule_appointment", lead_id=5),
        ),
        ("Cancel the appointment", tool("cancel_appointment", appointment_id=5)),
        (
            "Cancel the appointment with Grace Kim",
            tool("cancel_appointment", appointment_id=8),
        ),
    ],
)
def test_unknown_record_is_asked_for_instead_of_invented(message, reply):
    result, execute = ask(message, reply)
    execute.assert_not_awaited()
    assert result["confirmation"] is None and result["error"] is None
    assert "nothing was changed" in result["answer"] or "ما اتغيّرش" in result["answer"]


def test_shared_name_lists_the_people_and_changes_nothing():
    result, execute = ask(
        "Mark Owen as contacted", tool("mark_lead_contacted", lead_id=5)
    )
    execute.assert_not_awaited()
    assert (
        result["confirmation"] is None
        and "Owen Park" in result["answer"]
        and "Owen Miles" in result["answer"]
    )
    assert (
        result["references"]
        .splitlines()[1]
        .startswith("2) lead_id=12, full_name=Owen Miles")
    )


@pytest.mark.parametrize(
    "answer, lead_id",
    [
        ("the first one", 5),
        ("2", 12),
        ("Owen Miles", 12),
        ("miles", 12),
        ("12", 12),
        ("التاني", 12),
        ("the last one", 12),
        ("lead number 5", 5),
    ],
)
def test_picking_from_the_list_completes_the_first_request(answer, lead_id):
    listed, _ = ask(
        "Mark Owen as contacted",
        {"action": "final", "answer": "Which lead number?"},
        {"action": "mark_lead_contacted"},
    )
    history = [
        ConversationTurn(
            user="Mark Owen as contacted",
            assistant=listed["answer"],
            references=listed["references"],
        )
    ]
    result, execute = ask(
        answer, tool("mark_lead_contacted", lead_id=1), history=history
    )
    execute.assert_not_awaited()
    assert result["confirmation"] == {
        "tool_name": "mark_lead_contacted",
        "arguments": {"lead_id": lead_id},
    }


def test_another_request_after_the_list_is_not_taken_for_a_pick():
    history = [
        ConversationTurn(
            user="Mark Owen as contacted",
            assistant="Which one do you mean?",
            references="1) lead_id=5, full_name=Owen Park\n2) lead_id=12, full_name=Owen Miles",
        )
    ]
    assert (
        picked_choice("disqualify the first one", history) is None
        and picked_choice("Owen", history) is None
        and picked_choice("the third", history) is None
    )
    assert (
        picked_choice(
            "the first one",
            [
                ConversationTurn(
                    user="hi", assistant="Hello", references=history[0].references
                )
            ],
        )
        is None
    )


@pytest.mark.parametrize(
    "message, model_id, expected",
    [
        ("mark lead 5 as contacted", 5, 5),
        ("سجل إن العميل رقم 5 اتكلمت معاه", 50, 5),
        ("mark 5 as contacted", 5, 5),
    ],
)
def test_number_written_by_the_user_still_works_without_a_question(
    message, model_id, expected
):
    result, execute = ask(
        message, tool("mark_lead_contacted", lead_id=model_id), "Done."
    )
    assert result["confirmation"] is None
    execute.assert_awaited_once_with(
        tool_name="mark_lead_contacted", arguments={"lead_id": expected}
    )


def test_planner_that_asks_for_a_number_gets_the_named_lead():
    result, execute = ask(
        "Assign Owen Park to Priya Nair",
        {"action": "final", "answer": "Which lead number?"},
        tool("assign_lead", lead_id=5, employee_name="Priya Nair"),
    )
    execute.assert_not_awaited()
    assert result["confirmation"] == {
        "tool_name": "assign_lead",
        "arguments": {"lead_id": 5, "employee_name": "Priya Nair"},
    }
    assert "Owen Park" in result["answer"]


def test_another_whole_name_replaces_the_record_of_the_conversation():
    history = [
        ConversationTurn(
            user="show Grace Kim",
            assistant="Here.",
            references="1) lead_id=8, full_name=Grace Kim",
        )
    ]
    result, _ = ask(
        "mark Julia Stone as contacted",
        {"type": "record", "records": ["lead_id=8"]},
        tool("mark_lead_contacted", lead_id=8),
        history=history,
    )
    assert result["confirmation"]["arguments"] == {"lead_id": 11}
    result, _ = ask(
        "mark her as contacted",
        {"type": "record", "records": ["lead_id=8"]},
        tool("mark_lead_contacted", lead_id=8),
        history=history,
    )
    assert (
        result["confirmation"]["arguments"] == {"lead_id": 8}
        and "Grace Kim" in result["answer"]
    )


def test_appointment_is_found_by_its_client():
    past = visit(40, 8, "Grace Kim", SOON - timedelta(days=30))
    visits = [
        visit(41, 8, "Grace Kim"),
        past,
        visit(50, 5, "Owen Park"),
        visit(51, 5, "Owen Park", SOON + timedelta(days=1)),
    ]
    result, execute = ask(
        "Cancel the appointment with Grace Kim",
        tool("cancel_appointment", appointment_id=8),
        visits=visits,
    )
    assert (
        result["confirmation"]["arguments"] == {"appointment_id": 41}
        and "Grace Kim" in result["answer"]
    )
    result, _ = ask(
        "Grace Kim did not come to the appointment",
        tool("mark_no_show", appointment_id=8),
        visits=visits,
    )
    assert result["confirmation"]["arguments"] == {"appointment_id": 40}
    result, again = ask(
        "الغي ميعاد Owen Park",
        tool("cancel_appointment", appointment_id=5),
        visits=visits,
    )
    assert (
        result["confirmation"] is None
        and "50" in result["answer"]
        and "51" in result["answer"]
    )
    execute.assert_not_awaited(), again.assert_not_awaited()


def test_open_appointments_come_from_the_appointment_service_with_the_users_own_access():
    def row(number, start):
        return AppointmentModel(
            id=number,
            lead_id=8,
            employee_id=7,
            scheduled_start=start,
            scheduled_end=start + timedelta(minutes=30),
            status=AppointmentStatus.SCHEDULED,
            calendar_sync_status=CalendarSyncStatus.SYNCED,
        )

    tools = CRMToolExecutor.__new__(CRMToolExecutor)
    tools.appointment_service = create_autospec(AppointmentService, instance=True)
    tools.appointment_service.list_appointments.return_value = [
        row(40, SOON - timedelta(days=30)),
        row(41, SOON),
    ]
    tools.lead_repository, tools.lead_service = (
        SimpleNamespace(get_by_id=lambda lead_id: LEADS[3]),
        SimpleNamespace(_can_modify_lead=lambda lead: True),
    )
    assert [
        (item["appointment_id"], item["lead_name"])
        for item in tools.appointments_of([8], past=False)
    ] == [(41, "Grace Kim")]
    assert [
        item["appointment_id"] for item in tools.appointments_of([8], past=True)
    ] == [40]
    tools.appointment_service.list_appointments.side_effect = (
        AppointmentPermissionDeniedError("no")
    )
    assert tools.appointments_of([8], past=False) == []


def test_appointments_of_a_named_client_are_listed_without_a_question():
    result, execute = ask(
        "وريني مواعيد Grace Kim", tool("list_appointments", lead_id=1), "Here."
    )
    execute.assert_awaited_once_with(
        tool_name="list_appointments", arguments={"lead_id": 8}
    )
    assert result["confirmation"] is None
    _, execute = ask(
        "وريني مواعيد جريس كيم",
        tool("list_appointments", employee_id=1, status="completed"),
        "Here.",
    )
    execute.assert_awaited_once_with(
        tool_name="list_appointments", arguments={"lead_id": 8}
    )
    _, execute = ask("وريني مواعيدي", tool("list_appointments", employee_id=1), "Here.")
    execute.assert_awaited_once_with(
        tool_name="list_appointments", arguments={"employee_id": 1}
    )


@pytest.mark.parametrize(
    "key, text, ids",
    [
        ("lead_id", "book lead 5 at 3 pm", {5}),
        ("lead_id", "Book lead 5 March 3 at 2pm", {5}),
        ("lead_id", "العميل رقم 5 الساعة 1", {5}),
        ("lead_id", "Lead 5 Mina Adel", {5}),
        ("lead_id", "lead tomorrow at 5", set()),
        ("appointment_id", "احجز ميعاد 5 العصر", set()),
        ("appointment_id", "appointment 5 March", set()),
        ("appointment_id", "appointment number 5 March 3", {5}),
        ("appointment_id", "الغي الميعاد رقم 7", {7}),
        ("appointment_id", "the appointment of lead 9", set()),
    ],
)
def test_only_numbers_written_as_ids_are_ids(key, text, ids):
    assert written_ids(key, text) == ids


@pytest.mark.parametrize(
    "text, numbers",
    [
        ("qualify 5", {5}),
        ("book at 3 for 30 minutes", set()),
        ("from 3 to 4", set()),
        ("الساعة 1 الضهر يوم 2027-01-05", set()),
        ("lead 5 or 6", {6}),
    ],
)
def test_times_are_not_taken_for_ids(text, numbers):
    assert bare_numbers(text) == numbers


@pytest.mark.parametrize(
    "message, reply, lead_id, name",
    [
        (
            "احجز مع جريس كيم بكرة الساعة 5",
            tool(
                "schedule_appointment",
                lead_id=1,
                scheduled_start="2027-01-05T17:00:00",
                scheduled_end="2027-01-05T18:00:00",
            ),
            8,
            "Grace Kim",
        ),
        (
            "ابعت ايميل لجوليا ستون",
            tool("prepare_lead_email", lead_id=2, subject="s", body="b"),
            11,
            "Julia Stone",
        ),
        ("أهّل فيكتور", tool("qualify_lead", lead_id=2), 1, "Victor Lang"),
        (
            "mark Mona Adel as contacted",
            tool("mark_lead_contacted", lead_id=2),
            20,
            "منى عادل",
        ),
    ],
)
def test_name_in_the_other_alphabet_is_found_and_shown_before_anything_changes(
    message, reply, lead_id, name
):
    result, execute = ask(message, reply)
    execute.assert_not_awaited()
    assert (
        result["confirmation"]["arguments"]["lead_id"] == lead_id
        and name in result["answer"]
    )


@pytest.mark.parametrize(
    "message, employee, lead_id",
    [
        ("عيّن أوين بارك لبريا ناير", "أوين بارك", 5),
        ("عيّن Owen Park لبريا", "بريا", 5),
        ("عيّن العميل رقم 5 لبريا ناير", "بريا ناير", 5),
    ],
)
def test_employee_named_in_the_other_alphabet_is_shown_before_assigning(
    message, employee, lead_id
):
    result, execute = ask(
        message, tool("assign_lead", lead_id=lead_id, employee_name=employee)
    )
    execute.assert_not_awaited()
    assert (
        result["confirmation"]["arguments"]
        == {"lead_id": lead_id, "employee_name": "Priya Nair"}
        and "Priya Nair" in result["answer"]
    )


def test_employee_written_as_saved_or_unknown_is_left_alone():
    _, execute = ask(
        "assign lead 5 to Priya Nair",
        tool("assign_lead", lead_id=5, employee_name="Priya Nair"),
        "Done.",
    )
    execute.assert_awaited_once_with(
        tool_name="assign_lead", arguments={"lead_id": 5, "employee_name": "Priya Nair"}
    )
    _, execute = ask(
        "assign lead 5 to Zoe",
        tool("assign_lead", lead_id=5, employee_name="Zoe"),
        "Not found.",
    )
    execute.assert_awaited_once_with(
        tool_name="assign_lead", arguments={"lead_id": 5, "employee_name": "Zoe"}
    )


def test_looking_for_a_person_only_searches():
    result, execute = ask(
        "دورلي على العميل جريس كيم", {"action": "final", "answer": "من هو؟"}, "Here."
    )
    execute.assert_awaited_once_with(
        tool_name="list_leads", arguments={"search": "Grace Kim"}
    )
    assert result["confirmation"] is None
    _, execute = ask("find Owen", {"action": "final", "answer": "Who?"}, "Here.")
    execute.assert_awaited_once_with(
        tool_name="list_leads", arguments={"search": "Owen"}
    )


@pytest.mark.parametrize(
    "message, reply, arguments",
    [
        (
            "هات عملاء Priya Nair",
            tool("list_leads", search="Priya Nair"),
            {"employee_name": "Priya Nair"},
        ),
        (
            "وريني العملاء بتوع بريا ناير",
            tool("list_leads", search="بريا ناير"),
            {"employee_name": "Priya Nair"},
        ),
        (
            "عملاء بريا المؤهلين",
            tool("list_leads", status="qualified"),
            {"employee_name": "Priya Nair", "status": "qualified"},
        ),
        (
            "كام عميل عند بريا؟",
            tool("list_leads", status="qualified", search="بريا"),
            {"employee_name": "Priya Nair"},
        ),
        (
            "Show Priya Nair's leads",
            tool("list_leads", status="new, contacted, qualified"),
            {"employee_name": "Priya Nair"},
        ),
        (
            "How many leads does Priya have?",
            tool("analyze_crm", question="x"),
            {"employee_name": "Priya Nair"},
        ),
        (
            "Which leads are assigned to Tom Becker?",
            tool("list_leads", status="qualified", sales_agent="Tom Becker"),
            {"employee_name": "Tom Becker"},
        ),
        (
            "Priya's leads from Harbor",
            tool("list_leads", search="Harbor"),
            {"employee_name": "Priya Nair", "search": "Harbor"},
        ),
        (
            "find leads from Stone Bakery",
            tool("list_leads", search="Stone Bakery"),
            {"search": "Stone Bakery"},
        ),
        (
            "دورلي على العميل Grace Kim",
            tool("list_leads", search="Grace Kim"),
            {"search": "Grace Kim"},
        ),
        ("leads of employee 3", tool("list_leads", employee_id=3), {"employee_id": 3}),
        (
            "Show my qualified leads",
            tool("list_leads", status="qualified", employee_id=7),
            {"status": "qualified"},
        ),
        (
            "leads assigned to Zoe Quinn",
            tool("list_leads", sales_agent="Zoe Quinn"),
            {"employee_name": "Zoe Quinn"},
        ),
    ],
)
def test_leads_of_an_employee(message, reply, arguments):
    result, execute = ask(message, reply, "Here.")
    execute.assert_awaited_once_with(tool_name="list_leads", arguments=arguments)
    assert result["confirmation"] is None


@pytest.mark.parametrize(
    "message, arguments",
    [
        ("وريني مواعيد Priya Nair", {"employee_id": 2}),
        ("Show the appointments of Priya", {"employee_id": 2}),
        (
            "مواعيد تم إلغاؤها لبريا ناير ملغية",
            {"employee_id": 2, "status": "cancelled"},
        ),
    ],
)
def test_appointments_of_an_employee_are_not_the_askers_own(message, arguments):
    _, execute = ask(
        message,
        tool("list_appointments", employee_id=3, status="cancelled", lead_id=None),
        "Here.",
    )
    execute.assert_awaited_once_with(tool_name="list_appointments", arguments=arguments)


def test_employees_sharing_a_name_are_asked_about():
    result, execute = ask("Show Tom's leads", tool("list_leads", sales_agent="Tom"))
    execute.assert_not_awaited()
    assert (
        "Tom Becker" in result["answer"]
        and "Tom Ford" in result["answer"]
        and result["error"] is None
    )


def test_names_that_sound_alike_are_listed():
    people = [lead(1, "Hassan Ali"), lead(2, "Hussein Ali"), lead(3, "Tom Becker")]
    result, _ = ask("أهّل حسن علي", tool("qualify_lead", lead_id=3), leads=people)
    assert (
        result["confirmation"] is None
        and "Hassan Ali" in result["answer"]
        and "Hussein Ali" in result["answer"]
    )
    history = [
        ConversationTurn(
            user="أهّل أوين",
            assistant="تقصد أنهي واحد؟",
            references="1) lead_id=5, full_name=Owen Park\n2) lead_id=12, full_name=Owen Miles",
        )
    ]
    assert "رقم 12" in picked_choice("أوين مايلز", history).text


def test_exact_spelling_wins_over_a_name_that_only_sounds_the_same():
    people = [lead(1, "Mona Adel"), lead(2, "منى عادل")]
    assert [row.id for row in match_names("كلمت منى عادل", people)[0]] == [2] and [
        row.id for row in match_names("called Mona Adel", people)[0]
    ] == [1]


@pytest.mark.parametrize(
    "message",
    [
        "احجز مع حد بكرة الساعة 5 العصر لمدة ساعة",
        "سجل إني كلمت العميل النهارده",
        "خليه يوم الخميس الجاي",
        "Book a meeting with a client tomorrow at 5",
        "Mark the lead as contacted",
    ],
)
def test_everyday_words_are_not_taken_for_names(message):
    people = [
        lead(1, "Tom Becker"),
        lead(2, "Chloe Bennett"),
        lead(3, "بكر توفيق"),
        lead(4, "مارك سعيد"),
        lead(5, "Sam Baker"),
        lead(6, "Khaled Omar"),
    ]
    assert match_names(message, people) == ([], False)


@pytest.mark.parametrize(
    "latin, arabic, alike",
    [
        ("Mohamed", "محمد", True),
        ("Youssef", "يوسف", True),
        ("Chloe", "كلوي", True),
        ("Charles", "تشارلز", True),
        ("Rachel", "راشيل", True),
        ("Wright", "رايت", True),
        ("George", "جورج", True),
        ("Owen", "أوين", True),
        ("Grace", "جورج", False),
        ("Kim", "كمال", False),
        ("Ali", "لي", False),
        ("Omar", "أمير", True),
        ("Mona", "منال", False),
    ],
)
def test_sound_of_common_names(latin, arabic, alike):
    assert sounds_alike(latin.lower(), words_of(arabic)[0]) is alike
    assert not sounds_alike(
        latin.lower(), latin.lower()
    )  # The same alphabet is compared by spelling.


def test_names_match_whole_words_only():
    assert match_names("mark ann as contacted", [lead(1, "Joanna Lee")]) == ([], False)
    assert match_names("", LEADS) == ([], False)


def test_names_are_looked_up_only_among_leads_the_user_may_open(crm):  # noqa: F811
    def names(user):
        service = LeadService(
            LeadRepository(crm.db),
            EmployeeRepository(crm.db),
            crm.db.get(UserModel, user),
        )
        return [row.full_name for row in service.list_names()]

    assert names(ADMIN) == ["Waiting", "Foreign", "Created", "Assigned"]
    assert (
        names(AGENT) == ["Created", "Assigned"]
        and names(LONE_AGENT) == []
        and names(EMPLOYEE) == []
    )
