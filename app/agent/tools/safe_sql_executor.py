from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlglot import exp, parse


class SQLValidationError(Exception):
    """Raised when generated SQL is not safe to execute."""


class SafeSQLExecutor:
    ALLOWED_TABLES = {
        "opportunities",
        "employees",
        "products",
        "accounts",
    }
    FORBIDDEN_NODE_TYPES = {
        "Insert",
        "Update",
        "Delete",
        "Create",
        "Drop",
        "Alter",
        "Merge",
        "Command",
    }

    def __init__(
        self,
        engine: Engine,
        max_rows: int = 100,
        timeout_ms: int = 5000,
    ):
        self.engine = engine
        self.max_rows = max_rows
        self.timeout_ms = timeout_ms

    def validate(
        self,
        sql: str,
    ) -> str:
        sql = sql.strip()
        if not sql:
            raise SQLValidationError("SQL query cannot be empty.")

        try:
            statements = parse(
                sql,
                read="postgres",
            )
        except Exception as exc:
            raise SQLValidationError("SQL query could not be parsed.") from exc

        if len(statements) != 1:
            raise SQLValidationError("Only one SQL statement is allowed.")

        statement = statements[0]

        if not isinstance(statement, exp.Select):
            raise SQLValidationError("Only SELECT queries are allowed.")

        for node in statement.walk():
            node_type = type(node).__name__

            if node_type in self.FORBIDDEN_NODE_TYPES:
                raise SQLValidationError(f"SQL operation '{node_type}' is not allowed.")

        tables = {table.name for table in statement.find_all(exp.Table)}
        forbidden_tables = tables - self.ALLOWED_TABLES
        if forbidden_tables:
            raise SQLValidationError(
                "SQL query contains tables that are not allowed: "
                + ", ".join(sorted(forbidden_tables))
            )

        return statement.sql(
            dialect="postgres",
        )

    def execute(
        self,
        sql: str,
    ) -> dict:
        validated_sql = self.validate(sql)
        safe_sql = f""" SELECT * FROM ({validated_sql}) AS safe_query LIMIT :max_rows"""

        with self.engine.connect() as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(
                    text(f"SET LOCAL statement_timeout = '{self.timeout_ms}ms'")
                )
                result = connection.execute(
                    text(safe_sql),
                    {
                        "max_rows": self.max_rows,
                    },
                )
                rows = [dict(row) for row in result.mappings().all()]

        return {
            "sql": validated_sql,
            "rows": rows,
            "count": len(rows),
        }
