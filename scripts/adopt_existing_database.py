"""Adopt the reviewed legacy CRM schema, atomically and without deleting rows.
Set MIGRATION_DATABASE_URL explicitly. Default is a read-only preflight; --apply mutates.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, inspect, text, MetaData, Enum
from alembic.config import Config
from alembic import command
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata
from app.model_registry import Base

ROOT = Path(__file__).resolve().parents[1]
RENAMES = [
    ("leads", "uq_leads_converted_opportunity_id", "ix_leads_converted_opportunity_id"),
    (
        "outbound_emails",
        "uq_outbound_emails_idempotency_key",
        "ix_outbound_emails_idempotency_key",
    ),
]


def baseline_metadata():
    metadata = MetaData()
    for table in Base.metadata.tables.values():
        table.to_metadata(metadata)
    for name in ("appointments", "outbound_emails"):
        for column in ("automation_archived_at", "automation_archive_reason"):
            metadata.tables[name]._columns.remove(metadata.tables[name].c[column])
    metadata.tables["appointments"]._columns.remove(
        metadata.tables["appointments"].c.calendar_delivery_claimed_at
    )
    table = metadata.tables["outbound_emails"]
    table._columns.remove(table.c.delivery_claimed_at)
    return metadata


def preflight(connection):
    inspector = inspect(connection)
    tables = set(inspector.get_table_names())
    if tables != set(Base.metadata.tables):
        raise RuntimeError(
            "Unexpected/missing tables or database already under Alembic; inspect before adopting."
        )
    expected = baseline_metadata()
    differences = compare_metadata(
        MigrationContext.configure(connection, opts={"compare_type": True}), expected
    )
    allowed = {("remove_index", old, table) for table, old, new in RENAMES} | {
        ("add_index", new, table) for table, old, new in RENAMES
    }
    for difference in differences:
        if not isinstance(difference, tuple) or difference[0] not in {
            "remove_index",
            "add_index",
        }:
            raise RuntimeError("Unexpected schema difference: " + str(difference))
        index = difference[1]
        if (difference[0], index.name, index.table.name) not in allowed:
            raise RuntimeError("Unexpected index difference: " + index.name)
        columns = [column.name for column in index.columns]
        required = (
            "converted_opportunity_id"
            if index.table.name == "leads"
            else "idempotency_key"
        )
        if not index.unique or columns != [required]:
            raise RuntimeError("Unexpected legacy index definition.")
    enums = dict(
        connection.execute(
            text(
                "SELECT t.typname,array_agg(e.enumlabel ORDER BY e.enumsortorder) FROM pg_type t JOIN pg_enum e ON e.enumtypid=t.oid GROUP BY t.typname"
            )
        ).all()
    )
    for table in expected.tables.values():
        for column in table.columns:
            if (
                isinstance(column.type, Enum)
                and enums.get(column.type.name) != column.type.enums
            ):
                raise RuntimeError("Enum definition mismatch: " + column.type.name)
    constraints = dict(
        connection.execute(
            text(
                "SELECT conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='appointments'::regclass"
            )
        ).all()
    )
    exclusion = constraints.get("ex_appointment_employee_overlap", "")
    if not all(
        part in exclusion
        for part in (
            "EXCLUDE USING gist",
            "employee_id WITH =",
            "tstzrange(scheduled_start, scheduled_end",
            "WITH &&",
            "SCHEDULED",
        )
    ):
        raise RuntimeError("Appointment overlap protection missing or incompatible.")
    if (
        constraints.get("uq_appointment_google_event")
        != "UNIQUE (google_calendar_id, google_event_id)"
    ):
        raise RuntimeError("Google event uniqueness differs.")
    if connection.scalar(
        text("SELECT count(*) FROM appointments WHERE scheduled_end <= scheduled_start")
    ):
        raise RuntimeError("Invalid appointment intervals require manual repair.")
    return inspector


def adopt(url, apply=False):
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with engine.begin() as connection:
            connection.execute(text("SET LOCAL lock_timeout='5s'"))
            if apply:
                connection.execute(
                    text(
                        "SELECT pg_advisory_xact_lock(hashtext('crm-schema-adoption'))"
                    )
                )
                names = ", ".join(
                    '"' + name + '"' for name in sorted(Base.metadata.tables)
                )
                connection.execute(
                    text("LOCK TABLE " + names + " IN ACCESS EXCLUSIVE MODE")
                )
            else:
                connection.execute(text("SET TRANSACTION READ ONLY"))
            inspector = preflight(connection)
            print("Legacy schema preflight passed.")
            if not apply:
                return
            for table, old, new in RENAMES:
                if old in {i["name"] for i in inspector.get_indexes(table)}:
                    connection.execute(text(f'ALTER INDEX "{old}" RENAME TO "{new}"'))
            if "ck_appointment_valid_time" not in {
                c["name"] for c in inspector.get_check_constraints("appointments")
            }:
                connection.execute(
                    text(
                        "ALTER TABLE appointments ADD CONSTRAINT ck_appointment_valid_time CHECK (scheduled_end > scheduled_start)"
                    )
                )
            if compare_metadata(
                MigrationContext.configure(connection, opts={"compare_type": True}),
                baseline_metadata(),
            ):
                raise RuntimeError(
                    "Schema still differs from baseline; transaction rolled back."
                )
            config = Config(str(ROOT / "alembic.ini"))
            config.attributes["connection"] = connection
            command.stamp(config, "0001_baseline")
            command.upgrade(config, "head")
            # Historical SENDING is ambiguous: block automatic provider replay.
            fenced = connection.execute(
                text(
                    "UPDATE outbound_emails SET delivery_claimed_at=CURRENT_TIMESTAMP WHERE status='SENDING' AND delivery_claimed_at IS NULL"
                )
            ).rowcount
            if compare_metadata(
                MigrationContext.configure(connection, opts={"compare_type": True}),
                Base.metadata,
            ):
                raise RuntimeError(
                    "Schema does not match head; transaction rolled back."
                )
            print(
                f"Adopted current schema; fenced {fenced} historical SENDING records from replay."
            )
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        parser.error(
            "MIGRATION_DATABASE_URL must explicitly identify the target database"
        )
    adopt(url, args.apply)
