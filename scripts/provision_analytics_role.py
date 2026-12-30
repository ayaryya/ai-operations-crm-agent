"""Provision a fresh read-only login for analytics SQL; never alter an existing role.
Explicit MIGRATION_DATABASE_URL is required. Output contains a secret: keep it private.
"""

import argparse
import os
from pathlib import Path
import secrets
import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

TABLES = ("opportunities", "employees", "products", "accounts")


def provision(admin_url, role, output, host=None):
    url = make_url(admin_url)
    output = Path(output)
    if output.exists():
        raise RuntimeError("Refusing to overwrite credentials")
    password = secrets.token_urlsafe(48)
    # host: how the API reaches the database, if different from how this script does.
    analytics_url = url.set(username=role, password=password, host=host or url.host)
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
            conn.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT"
                ).format(sql.Identifier(role), sql.Literal(password))
            )
            conn.execute(
                sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(
                    sql.Identifier(role)
                )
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
            for table in TABLES:
                conn.execute(
                    sql.SQL("GRANT SELECT ON TABLE public.{} TO {}").format(
                        sql.Identifier(table), sql.Identifier(role)
                    )
                )
            with output.open("x", encoding="utf-8") as handle:
                written = True
                handle.write(
                    "ANALYTICS_DATABASE_URL="
                    + analytics_url.render_as_string(hide_password=False)
                    + "\n"
                )
        print(
            "Read-only analytics role created; credentials saved without printing secrets."
        )
    except Exception:
        if written:
            output.unlink()
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--role", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--runtime-host",
        help="Database host written to the output, e.g. host.docker.internal",
    )
    args = parser.parse_args()
    if not os.getenv("MIGRATION_DATABASE_URL"):
        parser.error("Set MIGRATION_DATABASE_URL explicitly")
    provision(
        os.environ["MIGRATION_DATABASE_URL"], args.role, args.output, args.runtime_host
    )
