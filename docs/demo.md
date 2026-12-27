# Three-minute technical demo

This walkthrough uses synthetic records, an isolated PostgreSQL schema, Redis and an n8n echo workflow. It requires no Gmail account. The README animation illustrates the assertions in the approval test.

## Run from the repository root

Install the development requirements and Node.js as described in the [README](../README.md). Start Docker Desktop. Reserve loopback ports 55439, 16379 and 15679.

```powershell
docker compose -p crm-portfolio-test -f compose.integration.yml up -d
docker compose -p crm-portfolio-test -f compose.integration.yml logs n8n --tail 15
```

Wait until n8n has activated the echo workflow. On first boot this can take longer than the test readiness timeout. Then run in PowerShell:

```powershell
$env:CRM_RUN_INTEGRATION = "1"
python -m pytest tests/integration -v -s -k "human_email_approval"
python -m pytest tests -q
Remove-Item Env:CRM_RUN_INTEGRATION
docker compose -p crm-portfolio-test -f compose.integration.yml down
```

In Bash, prefix each pytest command with `CRM_RUN_INTEGRATION=1` instead of setting the PowerShell variable. The test database is disposable. Do not point tests at an existing CRM database.

## What to show

**0:00–0:35** Open [the executor](../app/agent/crm_tool_executor.py). Show the permission map. Explain why the model can prepare a draft but cannot approve it.

**0:35–1:20** Open [the integration test](../tests/integration/test_live_integration.py) and find `test_human_email_approval_callbacks_and_bounded_read_load`. Show the unauthenticated 401 and the withheld delivery claim. Run the targeted test above.

**1:20–2:10** Explain the 16 competing approvals. Look at the assertions for one accepted request, 15 conflicts and one mocked dispatch. The second claim returns false. The callback is repeated, then a late failure arrives. The stored status stays SENT. The printed latency covers 120 local appointment reads at concurrency eight, not Gmail delivery.

**2:10–3:00** Show the calendar concurrency test and [retry service](../app/services/calendar_retry_service.py). Explain why a calendar event can be looked up by deterministic ID while uncertain email delivery needs reconciliation. End on the full suite results.

Do not display local environment files, tokens, execution logs with real customers or provider dashboards in a recording.
