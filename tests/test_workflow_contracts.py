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


def test_follow_up_advances_loop_only_after_preparing_draft():
    data = workflow("CRM - Daily Lead Follow-Ups")
    assert targets(data, "Generate Follow-Up Draft1") == ["Validate Follow-Up Draft"]
    assert targets(data, "Validate Follow-Up Draft") == ["Prepare Draft"]
    assert targets(data, "Prepare Draft") == ["Loop Due Leads"]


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
    harness = (
        "const result = new Function('$json',"
        + json.dumps(code)
        + ")({text:"
        + json.dumps(raw)
        + "}); console.log(JSON.stringify(result));"
    )
    result = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=10
    )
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
