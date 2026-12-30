import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from app.agent.context import AgentUserContext
from app.agent.crm_agent import AgentDecision, CRMAgent
from app.agent.memory import (
    MAX_HISTORY_CHARS,
    ConversationTurn,
    describe_records,
    format_history,
    needs_confirmation,
    resolve_message,
)
from app.schemas.assistant import AssistantRequest

ROWS = [
    {
        "appointment_id": 21,
        "lead_id": 4,
        "scheduled_start": "2026-05-04 15:00",
        "scheduled_end": "2026-05-04 15:30",
        "notes": "private",
    },
    {
        "appointment_id": 27,
        "lead_id": 9,
        "scheduled_start": "2026-05-05 11:00",
        "scheduled_end": "2026-05-05 12:00",
        "notes": None,
    },
]
LISTED = describe_records("list_appointments", {"ok": True, "data": {"items": ROWS}})
HISTORY = [
    ConversationTurn(
        user="Show my appointments", assistant="You have two.", references=LISTED
    )
]


def replies(*items):
    llm = Mock()
    llm.chat.side_effect = [
        item if isinstance(item, str) else json.dumps(item) for item in items
    ]
    return llm


def record(*ids):
    return {"type": "record", "records": list(ids)}


def tool(name, **arguments):
    return {"action": "tool", "tool_name": name, "arguments": arguments}


def ask(llm, message, history=HISTORY, confirmed=None):
    executor = SimpleNamespace(
        execute=AsyncMock(
            return_value={"ok": True, "data": {"id": 27, "status": "cancelled"}}
        ),
        find_leads=lambda text, leave_out="": ([], False),
        lead_by_id=lambda lead_id: None,
    )
    agent = CRMAgent(
        llm, executor, AgentUserContext(user_id=1, role="admin", employee_id=None)
    )
    return asyncio.run(agent.run(message, history, confirmed)), executor.execute


def test_records_are_numbered_and_leave_out_notes():
    assert (
        LISTED.splitlines()[1]
        == "2) appointment_id=27, lead_id=9, scheduled_start=2026-05-05 11:00, scheduled_end=2026-05-05 12:00, minutes=60"
    )
    assert "private" not in LISTED
    assert (
        describe_records(
            "create_lead", {"ok": True, "data": {"id": 31, "full_name": "Mona\nAdel"}}
        )
        == "1) lead_id=31, full_name=Mona Adel"
    )
    assert describe_records("list_appointments", {"ok": False, "error": {}}) == ""


def test_first_message_costs_no_extra_model_call():
    llm = replies(tool("cancel_appointment", appointment_id=7), "Cancelled.")
    result, execute = ask(llm, "cancel appointment 7", history=[])
    assert llm.chat.call_count == 2 and result["confirmation"] is None
    execute.assert_awaited_once()


def test_follow_up_change_waits_for_confirmation_then_runs_exactly_what_was_shown():
    result, execute = ask(
        replies(
            record("appointment_id=27"), tool("cancel_appointment", appointment_id=27)
        ),
        "cancel the second one",
    )
    execute.assert_not_awaited()
    assert result["confirmation"] == {
        "tool_name": "cancel_appointment",
        "arguments": {"appointment_id": 27},
    }
    assert (
        "Appointment: 27" in result["answer"]
        and "2026-05-05 11:00" in result["answer"]
        and "Nothing has changed yet" in result["answer"]
    )
    assert result["references"].startswith("1) appointment_id=27")

    llm = replies("Cancelled.")
    result, execute = ask(
        llm,
        "cancel the second one",
        history=[],
        confirmed=AgentDecision(action="tool", **result["confirmation"]),
    )
    execute.assert_awaited_once_with(
        tool_name="cancel_appointment", arguments={"appointment_id": 27}
    )
    assert llm.chat.call_count == 1 and result["answer"] == "Cancelled."


def test_reading_follow_up_runs_without_confirmation():
    llm = replies(
        {"type": "rewrite", "request": "How many deals did we lose in 2025?"},
        tool("analyze_crm"),
        "Ten.",
    )
    result, execute = ask(llm, "and lost?")
    execute.assert_awaited_once_with(
        tool_name="analyze_crm",
        arguments={"question": "How many deals did we lose in 2025?"},
    )
    assert (
        result["resolved_message"] == "How many deals did we lose in 2025?"
        and result["confirmation"] is None
    )


def test_several_possible_records_are_listed_instead_of_guessed():
    llm = replies(record("appointment_id=21", "appointment_id=27"))
    result, execute = ask(llm, "الغيه")
    execute.assert_not_awaited()
    assert llm.chat.call_count == 1 and result["references"] == LISTED
    assert result["answer"].startswith("تقصد أنهي واحد؟\n1) رقم الميعاد: 21")


@pytest.mark.parametrize(
    "message, reply",
    [
        ("cancel it", record("appointment_id=99")),  # never shown
        ("cancel it", record("appointment_id=2")),  # only part of a shown id
        ("cancel it", record("appointment_id=.*")),
        (
            "cancel appointment 7",
            record("appointment_id=21"),
        ),  # the user named another one
        (
            "cancel appointment 7",
            {"type": "rewrite", "request": "cancel appointment 21"},
        ),
        ("cancel it", {"type": "rewrite", "request": "cancel appointment 99"}),
        ("hello", {"type": "complete"}),
        ("hello", "not json"),
        ("hello", "[]"),
        ("hello", {"type": "other"}),
    ],
)
def test_unreliable_resolutions_are_dropped(message, reply):
    assert resolve_message(replies(reply), message, HISTORY) is None


@pytest.mark.parametrize(
    "message, arguments, expected",
    [
        ("cancel appointment 7", {"appointment_id": 7}, False),
        ("الغي الميعاد رقم ٧", {"appointment_id": 7}, False),
        ("cancel my appointment", {"appointment_id": 7}, True),
        ("ميعاد بتاع الـ Lead رقم 9 الغيه", {"appointment_id": 9}, True),
        ("cancel the appointment of lead 9", {"appointment_id": 9}, True),
    ],
)
def test_change_on_an_id_the_user_did_not_write_needs_confirmation(
    message, arguments, expected
):
    assert (
        needs_confirmation("cancel_appointment", arguments, message, None) is expected
    )
    assert (
        needs_confirmation("list_appointments", arguments, message, "anything") is False
    )


def test_time_of_the_old_appointment_does_not_change_how_the_new_hour_is_read():
    history = [ConversationTurn(user="x", references=LISTED.replace("15:00", "09:00"))]
    llm = replies(
        record("appointment_id=21"),
        tool(
            "update_appointment",
            appointment_id=21,
            scheduled_start="2026-05-04T05:00",
            scheduled_end="2026-05-04T05:30",
        ),
    )
    result, _ = ask(llm, "make the first one at 5", history)
    assert "T17:00" in result["confirmation"]["arguments"]["scheduled_start"]


def test_correcting_a_proposal_never_offers_the_time_it_already_has():
    same = tool(
        "update_appointment",
        appointment_id=27,
        scheduled_start="2026-05-05T11:00",
        scheduled_end="2026-05-05T12:00",
    )
    result, execute = ask(replies(record("appointment_id=27"), same, same), "no, 6")
    execute.assert_not_awaited()
    assert result["confirmation"] is None and "nothing was changed" in result["answer"]


def test_question_with_its_own_time_is_not_answered_for_the_time_of_a_record():
    wrong = tool(
        "check_employee_availability",
        employee_name="Sara",
        scheduled_start="2026-05-04T15:00",
        scheduled_end="2026-05-04T15:30",
    )
    right = tool(
        "check_employee_availability",
        employee_name="Sara",
        scheduled_start="2026-05-04T14:00",
        scheduled_end="2026-05-04T15:00",
    )
    result, execute = ask(
        replies(record("appointment_id=21"), wrong, right, "Free."),
        "Is Sara free on May 4 at 2 pm?",
    )
    assert (
        "T14:00" in execute.await_args.kwargs["arguments"]["scheduled_start"]
        and result["answer"] == "Free."
    )


def test_correction_guidance_is_sent_only_while_a_proposal_is_open():
    from app.agent.memory import CORRECTION_PROMPT

    proposal, _ = ask(
        replies(
            record("appointment_id=27"), tool("cancel_appointment", appointment_id=27)
        ),
        "الغي التاني",
    )
    for assistant, expected in ((proposal["answer"], True), ("You have two.", False)):
        llm = replies({"type": "complete"})
        resolve_message(
            llm,
            "no",
            [ConversationTurn(user="x", assistant=assistant, references=LISTED)],
        )
        assert (
            CORRECTION_PROMPT in llm.chat.call_args.kwargs["messages"][0]["content"]
        ) is expected


def test_copied_old_time_is_asked_again_without_showing_it():
    old = tool(
        "update_appointment",
        appointment_id=21,
        scheduled_start="2026-05-04T15:00",
        scheduled_end="2026-05-04T15:30",
    )
    new = tool(
        "update_appointment",
        appointment_id=21,
        scheduled_start="2026-05-04T17:00",
        scheduled_end="2026-05-04T17:30",
    )
    llm = replies(record("appointment_id=21"), old, new)
    result, _ = ask(llm, "make the first one at 5")
    assert "T17:00" in result["confirmation"]["arguments"]["scheduled_start"]
    assert (
        "day=2026-05-04, minutes=30"
        in llm.chat.call_args.kwargs["messages"][-1]["content"]
    )


def test_client_name_is_shown_only_for_leads_the_user_may_open():
    from app.agent.crm_tool_executor import CRMToolExecutor

    leads = {
        4: SimpleNamespace(full_name="Mona", mine=True),
        9: SimpleNamespace(full_name="Secret", mine=False),
    }
    executor = SimpleNamespace(
        lead_repository=SimpleNamespace(get_by_id=leads.get),
        lead_service=SimpleNamespace(_can_modify_lead=lambda lead: lead.mine),
    )
    items = CRMToolExecutor._add_lead_names(
        executor, {"items": ROWS + [{"appointment_id": 1, "lead_id": 5}], "count": 3}
    )["items"]
    assert [item.get("lead_name") for item in items] == ["Mona", None, None]


def test_claim_without_action_becomes_a_proposal_or_an_honest_answer():
    claim = {"action": "final", "answer": "Cancelled successfully."}
    result, execute = ask(
        replies(record("appointment_id=27"), claim, {"action": "complete_appointment"}),
        "the second one is done",
    )
    assert result["confirmation"] == {
        "tool_name": "complete_appointment",
        "arguments": {"appointment_id": 27},
    }

    result, execute = ask(
        replies(record("appointment_id=27"), claim, {"action": "unclear"}),
        "hmm the second one",
    )
    execute.assert_not_awaited()
    assert (
        "successfully" not in result["answer"]
        and "nothing was changed" in result["answer"]
    )

    result, _ = ask(
        replies(claim, {"action": "cancel_appointment"}),
        "appointment 7, get rid of it",
        history=[],
    )
    assert result["confirmation"]["arguments"] == {"appointment_id": 7}


def test_history_stays_small_and_keeps_the_newest_turn():
    history = [
        ConversationTurn(
            user=f"question {number} " + "x" * 1900,
            assistant="y" * 4000,
            references="z" * 3000,
        )
        for number in range(20)
    ]
    shown = format_history(history)
    assert (
        "question 19" in shown
        and "question 0 " not in shown
        and len(shown) <= MAX_HISTORY_CHARS + 10
    )


def test_request_limits_history_and_confirms_only_known_changes():
    assert AssistantRequest(message="hi").history == []
    for body in (
        {"history": [{"user": "x"}] * 21},
        {"history": [{"user": "x" * 2001}]},
        {"confirm": {"tool_name": "analyze_crm", "arguments": {}}},
        {"confirm": {"tool_name": "drop_everything", "arguments": {}}},
    ):
        with pytest.raises(ValidationError):
            AssistantRequest(message="hi", **body)


def test_confirmed_change_still_checks_permission(monkeypatch):
    from app.agent import crm_tool_executor

    monkeypatch.setattr(
        crm_tool_executor, "has_permission", lambda user, permission: False
    )
    executor = crm_tool_executor.CRMToolExecutor(*[None] * 8)
    agent = CRMAgent(
        replies("No permission."),
        executor,
        AgentUserContext(user_id=1, role="viewer", employee_id=None),
    )
    result = asyncio.run(
        agent.run(
            "cancel",
            [],
            AgentDecision(
                action="tool",
                tool_name="cancel_appointment",
                arguments={"appointment_id": 7},
            ),
        )
    )
    assert result["tool_result"]["error"]["code"] == "permission_denied"


def test_every_confirmable_change_is_a_real_tool():
    from app.agent.crm_tool_executor import CRMToolExecutor
    from app.agent.memory import CHANGE_LABELS

    reads = {
        "get_opportunity_details",
        "search_opportunities",
        "analyze_crm",
        "list_appointments",
        "check_employee_availability",
        "list_leads",
    }
    assert set(CHANGE_LABELS) == set(CRMToolExecutor.TOOL_PERMISSIONS) - reads


@pytest.mark.parametrize("count, summarized", [(5, False), (6, True)])
def test_long_results_are_summarized_because_the_page_shows_the_table(
    count, summarized
):
    llm = replies("Done.")
    CRMAgent(llm, None, None)._answer(
        "Show my deals",
        {
            "ok": True,
            "data": {"items": [{"external_id": str(n)} for n in range(count)]},
        },
    )
    assert (
        "Do not list the rows" in llm.chat.call_args.kwargs["messages"][1]["content"]
    ) is summarized


@pytest.mark.parametrize(
    "message, arabic",
    [("هات عملاء Priya Nair", True), ("Show Priya Nair's leads", False)],
)
def test_arabic_question_is_answered_in_arabic(message, arabic):
    llm = Mock()
    CRMAgent(llm, None, None)._answer(message, {"ok": True, "data": {"items": []}})
    assert (
        "in Arabic" in llm.chat.call_args.kwargs["messages"][1]["content"]
    ) is arabic
