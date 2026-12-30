import os
from collections.abc import Generator
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Session,
    sessionmaker,
)

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not configured.")

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
)
# LLM-generated SQL should run as a login that can read only the reporting tables.
ANALYTICS_DATABASE_URL = os.getenv("ANALYTICS_DATABASE_URL")
analytics_engine = (
    create_engine(
        ANALYTICS_DATABASE_URL,
        pool_pre_ping=True,
    )
    if ANALYTICS_DATABASE_URL
    else (
        engine
        if os.getenv("APP_ENV", "development") in {"test", "development"}
        else None
    )
)


def validate_analytics():
    if os.getenv("APP_ENV") not in {"local", "staging", "production"}:
        return
    if analytics_engine is None or analytics_engine.url.username == engine.url.username:
        raise RuntimeError("Configure a separate ANALYTICS_DATABASE_URL")
    with analytics_engine.connect() as connection:
        valid = connection.exec_driver_sql("""
            SELECT current_setting('transaction_read_only') = 'on'
              AND NOT EXISTS (
                SELECT 1 FROM pg_tables WHERE schemaname = 'public'
                AND (has_table_privilege(quote_ident(schemaname)||'.'||quote_ident(tablename), 'INSERT,UPDATE,DELETE,TRUNCATE')
                  OR (tablename NOT IN ('employees','products','accounts','opportunities')
                      AND has_table_privilege(quote_ident(schemaname)||'.'||quote_ident(tablename), 'SELECT')))
              )
        """).scalar_one()
        if not valid:
            raise RuntimeError("Analytics role must have restricted read-only access")


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db

    finally:
        db.close()
