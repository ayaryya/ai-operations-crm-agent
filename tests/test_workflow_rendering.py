from scripts.render_n8n_workflows import render


def config(namespace, host):
    return {
        "CRM_DEPLOYMENT_NAMESPACE": namespace,
        "N8N_CRM_BASE_URL": host,
        "GOOGLE_CALENDAR_ID": "calendar@example.invalid",
        "N8N_HEADER_CREDENTIAL_ID": "header",
        "N8N_GMAIL_CREDENTIAL_ID": "gmail",
        "N8N_CALENDAR_CREDENTIAL_ID": "calendar",
        "N8N_GEMINI_CREDENTIAL_ID": "gemini",
    }


def test_same_templates_render_distinct_local_and_production_deployments():
    import json

    local = render(config("local", "http://crm-local:8000"))
    production = render(config("prod", "https://crm.example.invalid"))
    assert local["email"]["id"] != production["email"]["id"]
    assert "crm-local:8000" not in json.dumps(production)
    assert "host.docker.internal" not in json.dumps(production)
    assert "crmprodappointment" in json.dumps(production["calendar"])
    assert all(not w["active"] for w in production.values())
    connections = production["calendar"]["connections"]
    assert (
        connections["Incoming Webhook"]["main"][0][0]["node"] == "Claim Calendar Sync"
    )
    assert connections["Calendar Claimed?"]["main"][1] == []
    assert connections["Calendar Claimed?"]["main"][0][0]["node"] == "Webhook"
