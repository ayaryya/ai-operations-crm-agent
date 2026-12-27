import json
from pydantic import (
    BaseModel,
    ValidationError,
)
from app.agent.ollama_client import (
    OllamaClient,
)
from app.agent.tools.safe_sql_executor import (
    SafeSQLExecutor,
)


class SQLGenerationError(Exception):
    """Raised when the LLM cannot generate valid analytical SQL."""


class GeneratedSQL(BaseModel):
    can_answer: bool
    sql: str | None = None
    reason: str | None = None


class SQLAnalyticsTool:
    def __init__(
        self,
        llm: OllamaClient,
        sql_executor: SafeSQLExecutor,
    ):
        self.llm = llm
        self.sql_executor = sql_executor

    def generate_sql(
        self,
        question: str,
    ) -> str:
        question = question.strip()
        if not question:
            raise SQLGenerationError("Analytics question cannot be empty.")

        system_prompt = """
            You are a PostgreSQL analytics query generator for a CRM database.
            Your job is to convert the user's analytical question into ONE read-only SELECT query.

            DATABASE SCHEMA

            employees
            ---------
            id
            name

            products
            --------
            id
            name

            accounts
            --------
            id
            name

            opportunities
            -------------
            id
            external_id
            employee_id
            product_id
            account_id
            deal_stage
            engage_date
            close_date
            close_value


            RELATIONSHIPS

            opportunities.employee_id = employees.id
            opportunities.product_id = products.id
            opportunities.account_id = accounts.id


            RULES

            - Generate PostgreSQL SQL only.
            - Generate exactly one SELECT query.
            - Never generate INSERT.
            - Never generate UPDATE.
            - Never generate DELETE.
            - Never generate DROP.
            - Never generate ALTER.
            - Never generate CREATE.
            - Use only the tables and columns shown above.
            - Do not invent columns.
            - Join employees when the user's question needs sales agent names.
            - Join products when the user's question needs product names.
            - Join accounts when the user's question needs account names.
            - deal_stage = 'Won' means a won opportunity.
            - Use aggregations such as COUNT, SUM, AVG, GROUP BY and ORDER BY when appropriate.
            - Do not answer the user's question yourself.
            - Do not invent CRM values.

            If the question CAN be answered from this schema,return JSON exactly like:
            {"can_answer": true,"sql": "SELECT ...","reason": null}

            If the question CANNOT be answered using this schema,return:
            {"can_answer": false,"sql": null,"reason": "short explanation"}
            """
        response = self.llm.chat(
            messages=[
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": question,
                },
            ],
            format="json",
        )
        try:
            data = json.loads(response)
            generated = GeneratedSQL(**data)

        except (
            json.JSONDecodeError,
            ValidationError,
        ) as exc:
            raise SQLGenerationError(
                "The LLM returned an invalid SQL generation response."
            ) from exc

        if not generated.can_answer:
            raise SQLGenerationError(
                generated.reason
                or "The question cannot be answered from the CRM schema."
            )

        if not generated.sql:
            raise SQLGenerationError("The LLM did not generate SQL.")

        return generated.sql.strip()

    def run(
        self,
        question: str,
    ) -> dict:
        generated_sql = self.generate_sql(question)
        result = self.sql_executor.execute(generated_sql)
        return {
            "question": question,
            "sql": result["sql"],
            "rows": result["rows"],
            "count": result["count"],
        }
