from fastapi import FastAPI, HTTPException
from contextlib import asynccontextmanager
from sqlalchemy import text
from app.database import engine
from app.security.audit import AuditMiddleware, ReadOnlyMiddleware
from app.config import validate_runtime_config
from app.security.rate_limit import configured_limiter, RateLimitMiddleware
from starlette.concurrency import run_in_threadpool


@asynccontextmanager
async def lifespan(app):
    validate_runtime_config()
    limiter = configured_limiter()
    app.state.rate_limiter = limiter
    try:
        if limiter is not None:
            await run_in_threadpool(limiter.ping)
        yield
    finally:
        if limiter is not None:
            limiter.close()
        app.state.rate_limiter = None


from app.routers.operations import router as operations_router
from app.routers.opportunities import (
    router as opportunities_router,
)
from app.routers.assistant import (
    router as assistant_router,
)
from app.routers.auth import (
    router as auth_router,
)
from app.routers.n8n_integrations import (
    router as n8n_router,
)
from app.routers.outbound_emails import (
    router as outbound_email_router,
)
from app.routers.appointments import (
    router as appointments_router,
)

app = FastAPI(
    title="AI Operations & CRM Agent",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(ReadOnlyMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(AuditMiddleware)


@app.get("/health")
def health_check():
    return {
        "status": "ok",
    }


app.include_router(operations_router)
app.include_router(opportunities_router)
app.include_router(assistant_router)
app.include_router(auth_router)
app.include_router(n8n_router)
app.include_router(outbound_email_router)
app.include_router(appointments_router)


@app.get("/ready")
def readiness():
    try:
        limiter = getattr(app.state, "rate_limiter", None)
        if limiter is not None:
            limiter.ping()
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            revision = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        if revision != "0004_calendar_delivery_claim":
            raise RuntimeError("Schema revision mismatch")
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Database, schema or request protection unavailable.",
        )
    return {"status": "ready"}
