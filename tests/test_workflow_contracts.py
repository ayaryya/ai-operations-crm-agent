import json
import shutil
import subprocess
from pathlib import Path
import pytest

FIXTURES = Path(__file__).parent / "workflow_fixtures"


def workflow(name):
    return json.loads((FIXTURES / (name + ".json")).read_text(encoding="utf-8"))


def nodes(data):
    return {n["name"]: n for n in data["nodes"]}


def targets(data, source, branch=0):
    return [e["node"] for e in data["connections"][source]["main"][branch]]


def test_calendar_cancel_has_complete_success_and_error_paths():
    data = workflow("crm-appointment")
    rule = nodes(data)["Route Appointment Event"]["parameters"]["rules"]["values"][2]
    assert rule["conditions"]["conditions"][0]["rightValue"] == "appointment.cancelled"
    assert targets(data, "Verify Event Before Cancel") == [
        "Google Calendar Delete Request"
    ]
    assert targets(data, "Google Calendar Delete Request", 1) == [
        "Callback - Calendar Failed"
    ]
    assert targets(data, "Check Calendar Delete Result") == [
        "Callback - Cancel Success"
    ]


def test_calendar_event_keeps_its_notes_when_the_appointment_moves():
    template = FIXTURES.parents[1] / "n8n" / "templates" / "crm-appointment.json"
    data = nodes(json.loads(template.read_text(encoding="utf-8-sig")))
    assert (
        "appointment.notes" in data["Google Calendar Create"]["parameters"]["jsonBody"]
    )
    assert (
        "appointment.notes"
        in data["Google Calendar Update"]["parameters"]["updateFields"]["description"]
    )


def test_gmail_is_reachable_only_after_durable_claim():
    data = workflow("CRM - Send Email")
    assert targets(data, "Webhook") == ["Claim Approved Email"]
    assert targets(data, "Claim Approved Email") == ["Delivery Claimed?"]
    assert targets(data, "Delivery Claimed?") == ["Send Email - Gmail"]
    assert targets(data, "Delivery Claimed?", 1) == []
    gmail = nodes(data)["Send Email - Gmail"]
    assert not gmail["retryOnFail"]
    for key in ("sendTo", "subject", "message"):
        assert "$('Claim Approved Email')" in gmail["parameters"][key]


def test_emails_keep_their_lines_and_carry_no_n8n_signature():
    template = FIXTURES.parents[1] / "n8n" / "templates" / "CRM - Send Email.json"
    gmail = nodes(json.loads(template.read_text(encoding="utf-8-sig")))[
        "Send Email - Gmail"
    ]["parameters"]
    assert gmail["emailType"] == "text"
    assert gmail["options"]["appendAttribution"] is False


def test_follow_up_advances_loop_only_after_preparing_draft():
    data = workflow("CRM - Daily Lead Follow-Ups")
    assert targets(data, "Generate Follow-Up Draft1") == ["Validate Follow-Up Draft"]
    assert targets(data, "Validate Follow-Up Draft") == ["Prepare Draft"]
    assert targets(data, "Prepare Draft") == ["Loop Due Leads"]


def run_draft_node(code, raw, lead=None):
    lead = lead or {"full_name": "Mona Adel", "sender_name": "Sara Ali"}
    harness = (
        "const lead="
        + json.dumps(lead)
        + "; const result = new Function('$json','$',"
        + json.dumps(code)
        + ")({text:"
        + json.dumps(raw)
        + "},()=>({item:{json:lead}})); console.log(JSON.stringify(result));"
    )
    return subprocess.run(
        ["node", "-e", harness],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
    )


FALLBACK = "I hope you are doing well. I am following up"


@pytest.mark.parametrize(
    "body,expected",
    [
        (
            "Just checking in. We would be glad to set up a call.",
            "Just checking in. We would be glad to set up a call.",
        ),
        ("I wanted to follow up on the opportunity we discussed.", FALLBACK),
        ("I am following up on our recent conversation.", FALLBACK),
        ("Following up on your recent inquiry.", FALLBACK),
        (
            "Dear [Recipient's Name],\n\nJust checking in.\n\nBest regards,\n[Your Full Name]\n[Your Position]",
            "Just checking in.",
        ),
        ("Hello Mona!\nJust checking in.\nThank you,\nJohn Smith", "Just checking in."),
        (
            "Dear Dr. Mona Adel, just checking in. Best regards, John",
            "Just checking in.",
        ),
        (
            "Thank you for your time last week.\n\nShall we talk?",
            "Thank you for your time last week.\n\nShall we talk?",
        ),
        ("I am [Your Name] from {company}.", FALLBACK),
        ("Hope all is well at N/A.", FALLBACK),
        ("Dear Mona,", FALLBACK),
    ],
)
def test_follow_up_draft_uses_crm_names_and_has_no_blanks(body, expected):
    if not shutil.which("node"):
        pytest.skip("Node.js required to execute n8n Code node fixture")
    code = nodes(workflow("CRM - Daily Lead Follow-Ups"))["Validate Follow-Up Draft"][
        "parameters"
    ]["jsCode"]
    result = run_draft_node(code, json.dumps({"subject": "Hello [Name]", "body": body}))
    assert result.returncode == 0, result.stderr
    draft = json.loads(result.stdout)["json"]
    assert draft["subject"] == "Following up"
    assert draft["body"].startswith("Dear Mona Adel,\n\n" + expected)
    assert draft["body"].endswith("\n\nBest regards,\nSara Ali")
    assert not set("[]{}") & set(draft["body"]) and "John" not in draft["body"]


def test_follow_up_without_a_known_sender_has_no_blank_signature():
    if not shutil.which("node"):
        pytest.skip("Node.js required to execute n8n Code node fixture")
    code = nodes(workflow("CRM - Daily Lead Follow-Ups"))["Validate Follow-Up Draft"][
        "parameters"
    ]["jsCode"]
    result = run_draft_node(
        code,
        json.dumps({"subject": "Hi", "body": "Checking in."}),
        {"full_name": "منى  عادل\n", "sender_name": None},
    )
    assert (
        json.loads(result.stdout)["json"]["body"]
        == "Dear منى عادل,\n\nChecking in.\n\nBest regards"
    )


def test_follow_up_fixture_matches_the_deployed_template():
    template = json.loads(
        (
            Path(__file__).parents[1] / "n8n/templates/CRM - Daily Lead Follow-Ups.json"
        ).read_text(encoding="utf-8-sig")
    )
    fixture = workflow("CRM - Daily Lead Follow-Ups")
    assert (
        nodes(template)["Validate Follow-Up Draft"]["parameters"]
        == nodes(fixture)["Validate Follow-Up Draft"]["parameters"]
    )
    assert (
        nodes(template)["Generate Follow-Up Draft1"]["parameters"]
        == nodes(fixture)["Generate Follow-Up Draft1"]["parameters"]
    )


@pytest.mark.parametrize(
    "raw,valid",
    [
        ('{"subject":"Hello","body":"Follow up"}', True),
        ('```json\n{"subject":"Hello","body":"Follow up"}\n```', True),
        ('{"subject":"","body":"Follow up"}', False),
        ('{"subject":12,"body":"Follow up"}', False),
        ("not json", False),
    ],
)
def test_follow_up_validation_executes(raw, valid):
    if not shutil.which("node"):
        pytest.skip("Node.js required to execute n8n Code node fixture")
    code = nodes(workflow("CRM - Daily Lead Follow-Ups"))["Validate Follow-Up Draft"][
        "parameters"
    ]["jsCode"]
    result = run_draft_node(code, raw)
    assert (result.returncode == 0) == valid
    if valid:
        assert json.loads(result.stdout)["json"]["subject"] == "Hello"


def test_review_exports_are_unpublished_and_have_no_old_tunnel_urls():
    for path in FIXTURES.glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["active"] is False
        assert "trycloudflare.com" not in path.read_text(encoding="utf-8")
        assert all("credentials" not in n for n in data["nodes"])
        known = {n["name"] for n in data["nodes"]}
        for ports in data["connections"].values():
            for branches in ports.values():
                for branch in branches:
                    assert all(e["node"] in known for e in branch)
