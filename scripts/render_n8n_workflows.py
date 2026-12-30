"""Render unchanged n8n business workflows from explicit deployment configuration.
Secrets stay in n8n credentials; templates contain credential IDs, never secret values.
"""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse, quote
from uuid import uuid5, NAMESPACE_URL
from dotenv import dotenv_values

FILES = {
    "calendar": "crm-appointment.json",
    "email": "CRM - Send Email.json",
    "retry": "CRM - Calendar Sync Retry.json",
    "followups": "CRM - Daily Lead Follow-Ups.json",
}


def render(config, template_dir=None):
    root = template_dir or Path(__file__).resolve().parents[1] / "n8n" / "templates"
    namespace = config["CRM_DEPLOYMENT_NAMESPACE"]
    if not re.fullmatch("[a-v0-9]{1,20}", namespace):
        raise ValueError("Namespace must use Google event ID alphabet a-v/0-9")
    base = config["N8N_CRM_BASE_URL"].rstrip("/")
    parsed = urlparse(base)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Invalid callback base URL")
    values = {
        "CRM_BASE_URL": base,
        "NAMESPACE": namespace,
        "GOOGLE_CALENDAR_ID": config["GOOGLE_CALENDAR_ID"],
        "HEADER_CREDENTIAL_ID": config["N8N_HEADER_CREDENTIAL_ID"],
        "GMAIL_CREDENTIAL_ID": config["N8N_GMAIL_CREDENTIAL_ID"],
        "CALENDAR_CREDENTIAL_ID": config["N8N_CALENDAR_CREDENTIAL_ID"],
        "GEMINI_CREDENTIAL_ID": config.get("N8N_GEMINI_CREDENTIAL_ID", "unused"),
    }
    for value in values.values():
        if not value or any(char in value for char in "'\"\\\r\n"):
            raise ValueError("Unsafe or empty workflow configuration value")
    workflows = {}
    for kind, file in FILES.items():
        data = json.loads((root / file).read_text(encoding="utf-8-sig"))

        def replace(value):
            if isinstance(value, dict):
                return {k: replace(v) for k, v in value.items()}
            if isinstance(value, list):
                return [replace(v) for v in value]
            if isinstance(value, str):
                # Google HTTP URL paths need URL encoding; node resource IDs retain the original value.
                value = value.replace(
                    "/calendars/__GOOGLE_CALENDAR_ID__/",
                    "/calendars/" + quote(values["GOOGLE_CALENDAR_ID"], safe="") + "/",
                )
                for key, replacement in values.items():
                    value = value.replace("__" + key + "__", replacement)
                return value.replace("__WEBHOOK_PATH__", f"crm-{namespace}-{kind}")
            return value

        data = replace(data)
        data["id"] = f"crm{namespace}{kind}"
        data["name"] = f"CRM {namespace} - {kind}"
        data["active"] = False
        data.setdefault("settings", {})["timezone"] = config.get("APP_TIMEZONE", "UTC")
        for node in data["nodes"]:
            if node["type"] == "n8n-nodes-base.webhook":
                node["webhookId"] = str(uuid5(NAMESPACE_URL, f"crm:{namespace}:{kind}"))
        if re.search(r"__[A-Z_]+__", json.dumps(data)):
            raise ValueError("Unresolved template parameter")
        if (
            kind == "followups"
            and config.get("FOLLOWUP_PROVIDER", "gemini") == "ollama"
        ):
            base_url = config["OLLAMA_BASE_URL"].rstrip("/")
            if urlparse(base_url).scheme not in {"http", "https"}:
                raise ValueError("Invalid Ollama URL")
            model = config["OLLAMA_MODEL"]
            for node in data["nodes"]:
                if node["name"] == "Generate Follow-Up Draft1":
                    node["type"] = "n8n-nodes-base.httpRequest"
                    node["typeVersion"] = 4.5
                    prompt = (
                        "'Write the message part of a short, friendly business email that checks whether the recipient needs anything from us, in two to four sentences. Return JSON with subject and body only. '"
                        "+'The greeting and the signature are added later, so write neither. Do not write any person name, and leave nothing for someone to fill in (no square brackets). '"
                        "+'Do not mention an earlier conversation, meeting, inquiry or request: the CRM has no record of one. '"
                        "+'Do not invent facts, prices or commitments. CRM status: '+$json.status+($json.company_name ? '; company of the recipient: '+$json.company_name : '')"
                    )
                    node["parameters"] = {
                        "method": "POST",
                        "url": base_url + "/api/generate",
                        "sendBody": True,
                        "specifyBody": "json",
                        "jsonBody": "={{ {model: "
                        + json.dumps(model)
                        + ',stream:false,format:"json",think:false,options:{num_predict:300},prompt:'
                        + prompt
                        + "} }}",
                        "options": {"timeout": 180000},
                    }
                if node["name"] == "Google Gemini Chat Model1":
                    node["disabled"] = True
                if node["name"] == "Validate Follow-Up Draft":
                    node["parameters"]["jsCode"] = node["parameters"]["jsCode"].replace(
                        "const raw = $json.text;", "const raw = $json.response;"
                    )
            data["connections"].pop("Google Gemini Chat Model1", None)
            data["nodes"] = [
                n for n in data["nodes"] if n["name"] != "Google Gemini Chat Model1"
            ]
        workflows[kind] = data
    return workflows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    for kind, data in render(dotenv_values(args.env_file)).items():
        (output / (kind + ".json")).write_text(
            json.dumps(data, indent=2), encoding="utf-8"
        )
    print("Rendered four unpublished workflows; no provider actions were performed.")
