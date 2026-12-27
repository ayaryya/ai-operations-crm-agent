"""Provision a fresh restricted login; never reuse or alter an existing role.
Explicit MIGRATION_DATABASE_URL is required. Output contains a secret: keep it private.
"""

import argparse
import os
from pathlib import Path
import secrets
import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url


def provision(admin_url, role, output):
    url = make_url(admin_url)
    output = Path(output)
    if output.exists():
        raise RuntimeError("Refusing to overwrite credentials")
    password = secrets.token_urlsafe(48)
    runtime_url = url.set(username=role, password=password)
    written = False
    try:
        with psycopg.connect(
            host=url.host,
            port=url.port or 5432,
            dbname=url.database,
            user=url.username,
            password=url.password,
            connect_timeout=5,
        ) as conn:
            if conn.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)
            ).fetchone():
                raise RuntimeError(
                    "Role already exists; inspect instead of overwriting"
                )
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public'"
                )
            ]
            if "alembic_version" not in tables:
                raise RuntimeError(
                    "Migrate the database before provisioning runtime access"
                )
            conn.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT"
                ).format(sql.Identifier(role), sql.Literal(password))
            )
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(url.database), sql.Identifier(role)
                )
            )
            conn.execute(
                sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
                    sql.Identifier(role)
                )
            )
            for table in tables:
                privileges = (
                    sql.SQL("SELECT")
                    if table == "alembic_version"
                    else sql.SQL("SELECT, INSERT, UPDATE, DELETE")
                )
                conn.execute(
                    sql.SQL("GRANT {} ON TABLE public.{} TO {}").format(
                        privileges, sql.Identifier(table), sql.Identifier(role)
                    )
                )
            conn.execute(
                sql.SQL("GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {}").format(
                    sql.Identifier(role)
                )
            )
            if conn.execute(
                "SELECT has_schema_privilege(%s,'public','CREATE') OR has_database_privilege(%s,current_database(),'CREATE')",
                (role, role),
            ).fetchone()[0]:
                raise RuntimeError(
                    "Inherited PUBLIC creation rights must be reviewed; rolling back"
                )
            with output.open("x", encoding="utf-8") as handle:
                written = True
                handle.write(
                    "DATABASE_URL="
                    + runtime_url.render_as_string(hide_password=False)
                    + "\n"
                )
        print("Restricted role created; credentials saved without printing secrets.")
    except Exception:
        if written:
            output.unlink()
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if not os.getenv("MIGRATION_DATABASE_URL"):
        parser.error("Set MIGRATION_DATABASE_URL explicitly")
    provision(os.environ["MIGRATION_DATABASE_URL"], args.role, args.output)
