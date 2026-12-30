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
    ALLOWED_SCHEMAS = {
        "",
        "public",
    }
    # sqlglot node names. Anything else, including every function sqlglot does not
    # recognise (parsed as "Anonymous"), is rejected: functions such as query_to_xml
    # or pg_read_file can read data without naming a table.
    ALLOWED_FUNCTIONS = {
        # Logic and conversion
        "And",
        "Or",
        "Exists",
        "Case",
        "If",
        "Cast",
        "Coalesce",
        "Nullif",
        "Greatest",
        "Least",
        # Aggregates
        "Count",
        "Sum",
        "Avg",
        "Min",
        "Max",
        "GroupConcat",
        "ArrayAgg",
        "PercentileCont",
        "PercentileDisc",
        "Stddev",
        "StddevPop",
        "StddevSamp",
        "Variance",
        "VariancePop",
        # Window
        "RowNumber",
        "Rank",
        "DenseRank",
        "Ntile",
        "Lag",
        "Lead",
        "FirstValue",
        "LastValue",
        # Numbers, text and dates
        "Abs",
        "Round",
        "Floor",
        "Ceil",
        "Lower",
        "Upper",
        "Trim",
        "Length",
        "Concat",
        "Substring",
        "CurrentDate",
        "CurrentTimestamp",
        "Extract",
        "TimestampTrunc",
        "TimeToStr",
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

            if isinstance(node, exp.Func) and node_type not in self.ALLOWED_FUNCTIONS:
                raise SQLValidationError(
                    f"SQL function '{node.sql(dialect='postgres')[:80]}' is not allowed."
                )

            if isinstance(node, exp.Table) and (
                node.catalog or node.db not in self.ALLOWED_SCHEMAS
            ):
                raise SQLValidationError(
                    "SQL query may only use tables in the public schema."
                )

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
