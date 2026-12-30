# AI Operations CRM Agent

[Try the interactive dashboard with synthetic data](portfolio/showcase/README.md) | Run `python portfolio/showcase/start.py` with Docker running.

A bilingual Arabic and English sales CRM with a browser dashboard and an AI assistant that turns natural-language requests into permission-checked CRM actions. A sales rep can qualify a lead, schedule a meeting and prepare a follow-up. Sending the email requires a separate, authenticated approval.

**Python · FastAPI · PostgreSQL · SQLAlchemy · Ollama · n8n · Redis · Docker**

[Run the demo](docs/demo.md) · [Architecture](docs/architecture.md) · [Integration tests](tests/integration/test_live_integration.py) · [Workflow templates](n8n/templates)

![Illustrated replay of an email approval concurrency test](docs/approval.gif)

## What happens when two people click Approve?

The integration test submits **16 approval requests** for one pending draft using eight workers. One succeeds, 15 return HTTP 409, and the mocked dispatch is called once. A second delivery claim is refused. Duplicate success and late failure callbacks leave the message marked sent. The test exercises FastAPI and PostgreSQL with synthetic data. It does not send Gmail.

## Design

```mermaid
flowchart LR
  U[Sales user] --> API[FastAPI]
  API --> A[CRM agent]
  A <--> L[Ollama]
  A --> T[Permission-checked tools]
  T --> S[Business services]
  API -->|Human approval| S
  S --> P[(PostgreSQL)]
  API --> R[(Redis rate limits)]
  S -->|Webhook| N[n8n]
  N -->|Claim and callback| API
  N -->|After claim| G[Gmail / Calendar]
```

- **20 tools** cover lead routing, opportunity search, analytics, appointments and email preparation. The model proposes an action. The executor checks permissions and services enforce record-level rules.
- **Assistant confirmations** bind a proposed action to the user and exact arguments for five minutes. Return the complete confirmation object once. Email delivery still requires human approval.
- **Analytics** parses generated SQL with SQLGlot, restricts table access and executes a single SELECT in a read-only transaction with a timeout and row cap.
- **Scheduling** uses a PostgreSQL exclusion constraint to reject overlapping bookings. Versioned calendar events and attempt numbers protect against stale callbacks.
- **Delivery** separates human approval, dispatch, provider claim and acknowledgement. An uncertain email stays pending reconciliation to avoid an automatic duplicate send.

## Try it without credentials

Use Python 3.12, Node.js for workflow validation, and Docker Compose for integration checks. From the repository root, create and activate a virtual environment.

```bash
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# Windows PowerShell instead: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
```

The default run skips service-dependent checks. [Run the isolated demo](docs/demo.md) to include PostgreSQL, Redis and an n8n echo webhook. No external account or LLM download is required for the tests.

## Run the API locally

1. Copy `.env.example` to `.env`. Generate independent random values for the database password, JWT key and n8n secret. Run `python -c "import secrets; print(secrets.token_urlsafe(48))"` separately for each. Use the same database password in both `POSTGRES_PASSWORD` and `DATABASE_URL`.
2. Start a new development database with `docker compose up -d --wait db`. The default host port is 55432. Run `python -m alembic upgrade head` on this empty database.
3. Run `python -m app.create_dev_user` and choose the admin role for a disposable development account. Start `python -m uvicorn app.main:app --host 127.0.0.1 --port 18002`.
4. Open the [CRM dashboard](http://127.0.0.1:18002/ui/) and sign in. Switch languages, add a synthetic lead and explore the appointment and email queues. For API access, open [Swagger UI](http://127.0.0.1:18002/docs), call `POST /auth/login`, then paste the returned token into **Authorize**. Check `GET /auth/me` and `GET /opportunities`. A fresh database starts empty.
5. For natural language, run Ollama with the configured model available (default `qwen3:8b`). Try `POST /assistant` with `{"message":"Show the first five won opportunities"}`. Inspect `decision` and `tool_result` alongside the answer.

The development example leaves provider endpoints unconfigured. See [deployment notes](docs/architecture.md) before connecting external services. Never use example secrets or the development database owner as a server runtime login.

## Project map

| Directory | What to inspect |
| --- | --- |
| [app/static](app/static) | Arabic and English dashboard, forms, chat and approval queue |
| [app/agent](app/agent) | Planning, tool selection and SQL validation |
| [app/services](app/services) | Lead conversion, booking rules and reconciliation |
| [app/repositories](app/repositories) | Conditional updates, locks and persistence |
| [app/security](app/security) | JWT, Argon2, access scope and rate limits |
| [app/routers](app/routers) | API contracts, approval and callback handlers |
| [migrations](migrations) | Versioned PostgreSQL schema |
| [tests](tests) | Regression, workflow and isolated integration checks |

## Scope

Locally validated application. The repository ships no customer records, production credentials or hosted demo. Google writes are simulated in the test environment. Managers see their own opportunities and their direct reports' opportunities. Organization-wide SQL analytics is admin-only. Email approval requires an authorized human, who may also be the draft author. See [operational limits](docs/architecture.md#operational-limits) before a server rollout.
