# Architecture and deployment notes

The backend is a modular FastAPI application. The agent plans one tool call per request. An authenticated user context is supplied by the API, the executor checks a named permission, and services apply record-level rules. SQLAlchemy repositories handle data access. n8n runs separate workflows for email, calendar events, calendar retries and follow-up drafting.

## Delivery lifecycle

```mermaid
sequenceDiagram
  actor Rep
  participant API as CRM API
  participant DB as PostgreSQL
  participant N as n8n
  participant G as Gmail
  Rep->>API: Prepare draft
  API->>DB: Save PENDING_APPROVAL
  Rep->>API: Approve email
  API->>DB: Conditional approval and dispatch transition
  API->>N: Request delivery
  N->>API: Claim event ID
  API->>DB: Claim eligible record once
  alt First valid claim
    API-->>N: Canonical email
    N->>G: Send
    N->>API: Authenticated result
    API->>DB: Record outcome
  else Duplicate or archived
    API-->>N: claimed = false
  end
```

Calendar callbacks include a version and attempt number. A retry for the same event increments the attempt. A new business operation changes the version. The database rejects overlapping appointments for the same employee. Email delivery uncertainty is surfaced in the admin reconciliation report instead of triggering an automatic resend.

## Environment boundaries

- **Development** uses `.env.example` and the default Compose database. Keep sample data synthetic.
- **Integration** uses `compose.integration.yml` and a disposable schema. Only the echo workflow is imported. Provider calls are simulated.
- **Local runtime** uses `.env.runtime.example` and `compose.runtime.yml`. Supply an existing migrated PostgreSQL instance, n8n and Ollama. Redis and monitoring run alongside the API. This configuration is separate from the development quickstart.
- **Staging and server deployment** use separate Compose projects, databases, credentials, namespaces and OAuth redirects. Review the respective Compose files before use. Provide migration credentials only to the migration job. Provision a restricted runtime login using [the role script](../scripts/provision_runtime_role.py). The production example contains bootstrap settings and needs deployment-specific configuration.

## Configure workflows

Set the CRM callback base URL as seen from n8n, Google calendar ID and credential references in a private runtime file. Use separate deployment namespaces and secrets. Configure an n8n header credential named for your environment with header `X-Internal-Secret` matching the server secret. Google OAuth credentials stay inside n8n.

```bash
python scripts/render_n8n_workflows.py --env-file .env.runtime --output local-workflows
```

Review the four inactive outputs in a sandbox project. Bind sandbox credentials and confirm webhook URLs before publication. Avoid enabling duplicate schedules. The fixtures under tests are for assertions, not production imports.

## Operational limits

- Link managers to employees and populate employees.manager_id. A manager without an employee link sees no opportunities. Managers retain organization-wide lead, appointment and email workflows. Scheduled drafts use the lead creator.
- For local runtime, staging and production, provision a distinct read-only reporting role with [the analytics script](../scripts/provision_analytics_role.py) and set ANALYTICS_DATABASE_URL. Only admins can request SQL analytics.
- For production, use docker compose --env-file .env.production -f compose.prod.yml. Configure MIGRATION_DATABASE_URL for the migration job and DATABASE_URL for the restricted API. For a fresh database, start the database, run migrations, provision both restricted logins, then start the API.
- The health endpoint covers liveness. Readiness checks PostgreSQL, the expected schema revision and configured rate limiting. Neither proves Google delivery.
- Backups need separate storage, restore drills and protection of the n8n encryption key. The repository excludes dumps and credentials.
- Before public exposure configure HTTPS, proxy handling, independent secrets, restricted database grants and monitoring. The local concurrency check is not a production capacity benchmark.
