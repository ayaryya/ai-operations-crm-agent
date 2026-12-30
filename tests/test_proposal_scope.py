import pytest
from fastapi import HTTPException
from test_leads_and_users import ADMIN, AGENT, MANAGER, crm  # noqa: F401

from app.agent.crm_agent import CRMAgent
from app.security import proposals


def test_proposal_bound_to_actor_arguments_and_single_use(crm, monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama.test")
    executed = []

    async def run(self, message, history, confirmed):
        result = dict(answer="ok", decision=None, tool_result=None, error=None)
        if confirmed:
            executed.append(confirmed.arguments)
        else:
            result["confirmation"] = dict(
                tool_name="complete_appointment", arguments={"appointment_id": 27}
            )
        return result

    monkeypatch.setattr(CRMAgent, "run", run)

    def ask(actor, **kw):
        return crm(actor, "POST", "/assistant", message="finish it", **kw)

    action = ask(ADMIN).json()["confirmation"]
    assert ask(AGENT, confirm=action).status_code == 409
    assert (
        ask(ADMIN, confirm={**action, "arguments": {"appointment_id": 28}}).status_code
        == 409
    )
    assert (
        ask(ADMIN, confirm={**action, "tool_name": "mark_no_show"}).status_code == 409
    )
    assert ask(ADMIN, confirm=action).status_code == 200
    assert ask(ADMIN, confirm=action).status_code == 409
    assert executed == [{"appointment_id": 27}]


def test_expiry_and_no_local_fallback(monkeypatch):
    monkeypatch.setattr(proposals, "TTL", 0)
    token = proposals.proposal(1, {}, None)
    with pytest.raises(HTTPException) as err:
        proposals.proposal(1, {}, None, token)
    assert err.value.status_code == 409
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(HTTPException) as err:
        proposals.proposal(1, {}, None)
    assert err.value.status_code == 503


def test_deployed_analytics_requires_distinct_role(monkeypatch):
    from app import database

    monkeypatch.setenv("APP_ENV", "production")
    for candidate in (None, database.engine):
        monkeypatch.setattr(database, "analytics_engine", candidate)
        with pytest.raises(RuntimeError, match="ANALYTICS_DATABASE_URL"):
            database.validate_analytics()
