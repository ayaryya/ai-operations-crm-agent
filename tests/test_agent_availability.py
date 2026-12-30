import asyncio, threading
from types import SimpleNamespace
from unittest.mock import AsyncMock
import httpx
from app.agent.crm_agent import CRMAgent, AgentDecision


def test_model_wait_does_not_block_event_loop():
    entered = threading.Event()
    release = threading.Event()
    agent = CRMAgent.__new__(CRMAgent)
    agent.tool_executor = SimpleNamespace(find_leads=lambda text: ([], False))

    def plan(message):
        entered.set()
        assert release.wait(timeout=2), "Event loop was blocked by model planning"
        return AgentDecision(action="final", answer="ready")

    agent._plan = plan

    async def scenario():
        task = asyncio.create_task(agent.run("hello"))
        assert await asyncio.to_thread(entered.wait, 1)
        await asyncio.sleep(0.01)
        release.set()
        assert (await task)["answer"] == "ready"

    asyncio.run(scenario())


def test_model_failure_before_planning_cannot_execute_tools():
    agent = CRMAgent.__new__(CRMAgent)
    agent.tool_executor = AsyncMock()

    def plan(message):
        raise httpx.ConnectError("private URL")

    agent._plan = plan
    result = asyncio.run(agent.run("request"))
    assert result["error"]["code"] == "model_unavailable"
    assert "private URL" not in str(result)
    agent.tool_executor.execute.assert_not_called()


def test_summary_failure_preserves_committed_operation_result():
    agent = CRMAgent.__new__(CRMAgent)
    agent._plan = lambda message: AgentDecision(action="tool", tool_name="create_lead")
    agent.tool_executor = AsyncMock()
    agent.tool_executor.execute.return_value = {"ok": True, "data": {"id": 123}}

    def answer(**kwargs):
        raise httpx.ReadTimeout("private details")

    agent._answer = answer
    result = asyncio.run(agent.run("create synthetic lead"))
    assert result["tool_result"]["data"]["id"] == 123
    assert result["error"]["code"] == "summary_unavailable"
    assert agent.tool_executor.execute.await_count == 1
