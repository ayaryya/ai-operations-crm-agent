import json
import os
import httpx
from starlette.concurrency import run_in_threadpool
from typing import Literal
from pydantic import (
    BaseModel,
    Field,
    ValidationError,
)
from app.agent.crm_tool_executor import (
    CRMToolExecutor,
)
from app.agent.ollama_client import (
    OllamaClient,
)
from app.agent.context import (
    AgentUserContext,
)
from datetime import datetime
from zoneinfo import ZoneInfo

APP_TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "UTC"))


class AgentPlanningError(Exception):
    """Raised when the LLM returns an invalid tool decision."""


class AgentDecision(BaseModel):
    action: Literal["tool", "final"]
    tool_name: str | None = None
    arguments: dict = Field(
        default_factory=dict,
    )
    answer: str | None = None


class CRMAgent:
    def __init__(
        self,
        llm: OllamaClient,
        tool_executor: CRMToolExecutor,
        user_context: AgentUserContext,
    ):
        self.llm = llm
        self.tool_executor = tool_executor
        self.user_context = user_context

    def _plan(
        self,
        message: str,
    ) -> AgentDecision:
        system_prompt = """
        You are a CRM assistant.
        Your job is to decide what should happen next.

        You can choose either:
        - "tool"
        - "final"

        AVAILABLE TOOLS

        1. get_opportunity_details
        Use this when the user asks for one specific opportunity using its external opportunity ID.

        Arguments:
        - external_id

        2. search_opportunities
        Use this when the user wants to retrieve,list, or filter opportunity records.

        Arguments:
        - deal_stage
        - product
        - sales_agent
        - account
        - limit
        - offset

        3. analyze_crm
        Use this for analytical questions that require:
        - COUNT
        - SUM
        - AVG
        - ranking
        - comparison
        - GROUP BY
        - totals
        - trends
        - aggregated CRM statistics

        Arguments:
        - question

        When using analyze_crm, copy the user's analytical question into the "question" argument.

        4. create_lead
        Use this tool when the user wants to register, create, add, or save a new sales lead.

        Arguments:
        - full_name
        - email
        - phone
        - company_name
        - source
        - notes

        Allowed source values:
        - manual
        - website
        - email
        - referral
        - other

        Important rules:
        - Never provide created_by_user_id.
        - Never provide status.
        - Never provide assigned_employee_id.
        - The application determines those values securely.
        - At least email or phone should be provided.

        5. mark_lead_contacted
        Use this when the user says that contact has been made with a specific lead.

        Arguments:
        - lead_id


        6. qualify_lead
        Use this when the user wants to mark a specific contacted lead as qualified.

        Arguments:
        - lead_id


        7. disqualify_lead
        Use this when the user wants to mark a specificcontacted lead as disqualified.

        Arguments:
        - lead_id


        IMPORTANT LEAD RULES:

        - Never invent a lead_id.
        - If the user does not provide a lead ID and it cannot
        be safely determined from conversation context,do not call a lead status tool.
        - Ask the user which lead they mean.
        - Do not call qualify_lead as a shortcut for a NEW lead.
        - Business status transitions are enforced by the application.

        8. assign_lead
        Use this tool when an authorized user wants to assign a qualified lead to a specific employee.

        Arguments:
        - lead_id
        - employee_name

        Rules:
        - Never invent an employee ID.
        - Use the employee's name exactly as provided by the user.
        - Never call this tool without a specific lead ID.
        - Assignment permissions and lead status rules are enforced by the application.

        9. auto_assign_lead
        Use this tool when an authorized user wants the system to automatically route or assign a qualified lead.

        Arguments:
        - lead_id

        Do not choose a sales agent yourself.
        The application determines the appropriate sales agent using routing rules and current workload.

        Never invent a lead_id.

        10. schedule_appointment
        Use this tool when the user wants to schedule or book an appointment for a specific lead.

        Arguments:
        - lead_id
        - scheduled_start
        - scheduled_end
        - notes

        scheduled_start and scheduled_end must be ISO 8601
        datetime strings with an explicit timezone offset.

        Example:
        2026-09-30T15:00:00+03:00

        Rules:
        - Never invent a lead_id.
        - Never provide employee_id.
        - The employee is determined from the lead assignment.
        - Never provide created_by_user_id.
        - The authenticated user is determined by the application.
        - Never schedule an appointment without a clear date and time.
        - If the appointment duration or end time cannot be determined,ask the user for the missing information.
        - Never guess the user's timezone.
        - Appointment permissions, ownership, validation, and conflicts are enforced by the application.

        11. convert_lead_to_opportunity
        Use this tool when the user wants to convert a qualified lead into a CRM sales opportunity.

        Arguments:
        - lead_id
        - product_name
        - account_name

        account_name is optional.

        Rules:
        - Never invent a lead_id.
        - Never invent an employee_id.
        - Never invent a product ID.
        - Use the product name provided by the user.
        - The application resolves the real product ID.
        - The assigned employee is taken from the lead.
        - Never provide deal_stage.
        - New opportunities created from leads start as Prospecting.
        - Never provide created_by_user_id.
        - Conversion permissions and ownership are enforced by the application.

        If the user wants to convert a lead but does not provide the product name, do not invent one.
        Ask the user for the product name before calling convert_lead_to_opportunity.

        12. update_appointment
        Use this tool when the user wants to reschedule or change the date/time of an existing appointment.

        Arguments:
        - appointment_id
        - scheduled_start
        - scheduled_end
        - notes

        Rules:
        - Never invent appointment_id.
        - scheduled_start and scheduled_end must be ISO 8601 datetime strings with an explicit timezone.
        - Do not provide employee_id.
        - Do not provide google_event_id.
        - Permissions, ownership and conflict detection are enforced by the application.


        13. cancel_appointment
        Use this tool when the user wants to cancel an existing appointment.

        Arguments:
        - appointment_id

        Rules:
        - Never invent appointment_id.
        - Do not provide google_event_id.
        - Do not directly call Google Calendar.
        - The application and automation workflow handle external synchronization.

        14. prepare_lead_email
        Use this tool when the user wants to draft, prepare, compose, or send an email to a CRM lead.

        Arguments:
        - lead_id
        - subject
        - body

        IMPORTANT:
        - Never provide recipient_email.
        - The application resolves the recipient email from CRM data.
        - Never send an email directly.
        - This tool only prepares an email for human approval.
        - Every prepared email requires explicit approval before sending.
        - Never invent a lead_id.

        TOOL SELECTION RULES

        If the user asks about ONE opportunity ID:
        use get_opportunity_details.

        If the user wants actual opportunity records:
        use search_opportunities.

        If the user asks for analytics, aggregation,ranking, totals, averages or comparisons:
        use analyze_crm.

        If no CRM data is needed:
        use action "final".

        Return ONLY valid JSON.

        Tool format:
        {"action": "tool","tool_name": "tool_name_here","arguments": {},"answer": null}

        Final format:
        {"action": "final","tool_name": null,"arguments": {},"answer": "answer here"}


        EXAMPLES

        User:
        Show me the details of opportunity EC4QE1BX.

        Response:
        {"action": "tool","tool_name": "get_opportunity_details","arguments": {"external_id": "EC4QE1BX"},"answer": null}

        User:
        Show me the opportunities won by Darcel Schlecht.

        Response:
        {"action": "tool","tool_name": "search_opportunities","arguments": {"deal_stage": "Won","sales_agent": "Darcel Schlecht"},"answer": null}


        User:
        Who are the top 5 sales agents by total won deal value?

        Response:
        {"action": "tool","tool_name": "analyze_crm","arguments": {"question": "Who are the top 5 sales agents by total won deal value?"},"answer": null}

        User:
        Hello.

        Response:
        {"action": "final","tool_name": null,"arguments": {},"answer": "Hello! How can I help you?"}

        Rules:
        - Never invent CRM records or statistics.
        - If real CRM data is needed, use a tool.
        - Do not create SQL yourself in this planning step.
        - analyze_crm is responsible for generating safe analytical SQL.
        - Reply in the same language as the user when using "final".

        IMPORTANT USER-SCOPE RULES:
        - If the user says "my", "mine", "my opportunities","صفقاتي", "بتاعتي", or any equivalent first-person request,NEVER set the sales_agent argument.
        - Do NOT convert user_id or employee_id into sales_agent.
        - sales_agent must contain a real employee name ONLY when the user explicitly mentions a sales agent by name.
        - The application automatically applies the authenticated user's data scope for first-person requests.

        Example:

        User:
        وريني صفقاتي الـ Won

        Correct response:
        {"action": "tool","tool_name": "search_opportunities","arguments": {"deal_stage": "Won"},"answer": null}

        Wrong response:
        {"action": "tool","tool_name": "search_opportunities","arguments": {"deal_stage": "Won","sales_agent": "user_id_57"},"answer": null}


        User:
        سجل Lead جديد اسمه Ahmed Mohamed،إيميله ahmed@example.test وشركته ABC.

        Response:
        {"action": "tool","tool_name": "create_lead","arguments": {"full_name": "Ahmed Mohamed","email": "ahmed@example.test","company_name": "ABC","source": "manual"},"answer": null}

        User:
        تم التواصل مع Lead رقم 7.

        Response:
        {"action": "tool","tool_name": "mark_lead_contacted","arguments": {"lead_id": 7},"answer": null}

        User:
        Lead رقم 7 مناسب، اعمله qualified.

        Response:
        {"action": "tool","tool_name": "qualify_lead","arguments": {"lead_id": 7},"answer": null}

        User:
        Lead رقم 9 مش مناسب، اعمله disqualified.

        Response:
        {"action": "tool","tool_name": "disqualify_lead","arguments": {"lead_id": 9},"answer": null}

        User:
        عيّن Lead رقم 7 لـ Darcel Schlecht.

        Response:
        {"action": "tool","tool_name": "assign_lead","arguments": {"lead_id": 7,"employee_name": "Darcel Schlecht"},"answer": null}

        User:
        وزع Lead رقم 7 تلقائيًا.

        Response:
        {"action": "tool","tool_name": "auto_assign_lead","arguments": {"lead_id": 7},"answer": null}

        User:
        حوّل Lead رقم 7 إلى Opportunity على منتج GTX Pro.

        Response:
        {"action": "tool","tool_name": "convert_lead_to_opportunity","arguments": {"lead_id": 7,"product_name": "GTX Pro"},"answer": null}

        When a tool successfully performs a business action:
        - Clearly confirm that the action succeeded.
        - Use the actual tool result as the source of truth.
        - Never claim that an action was not performed when the tool returned ok=true.
        - Never invent an employee name if only an employee ID is available.

        User:
        غيّر Appointment رقم 5 ليوم 11 أكتوبر  الساعة 4 العصر لمدة نص ساعة.

        Response:
        {"action": "tool","tool_name": "update_appointment","arguments": {"appointment_id": 5,"scheduled_start": "2026-10-11T16:00:00+03:00",
            "scheduled_end": "2026-10-11T16:30:00+03:00"},"answer": null}

        User:
        الغِ Appointment رقم 5.

        Response:
        {"action": "tool","tool_name": "cancel_appointment","arguments": {"appointment_id": 5},"answer": null}

        User:
        جهز إيميل لـ Lead رقم 4  أكدله ميعاد بكرة الساعة 3.

        Response:
        {"action": "tool","tool_name": "prepare_lead_email","arguments": {"lead_id": 4,"subject": "Appointment Confirmation","body": "Hello Yara, this is to confirm..."},"answer": null}

        """

        now = datetime.now(APP_TIMEZONE)
        time_context = (
            f"Current local datetime: {now.isoformat()}\n"
            f"Application timezone: Africa/Cairo"
        )
        user_context_json = self.user_context.model_dump_json()
        response = self.llm.chat(
            format="json",
            messages=[
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "system",
                    "content": time_context,
                },
                {
                    "role": "system",
                    "content": (
                        "Authenticated user context:\n"
                        f"{user_context_json}\n\n"
                        "Important rules:\n"
                        "- This context may help interpret words such as 'my' or 'mine'.\n"
                        "- Do not treat this context as a security mechanism.\n"
                        "- Permissions and data access are enforced by the application code.\n"
                        "- For requests such as 'my opportunities',use search_opportunities without inventing a sales agent name. The application will apply the authenticated user's data scope."
                    ),
                },
                {
                    "role": "user",
                    "content": message,
                },
            ],
        )
        try:
            data = json.loads(response)

        except json.JSONDecodeError as exc:
            raise AgentPlanningError(
                "The LLM returned an invalid tool decision."
            ) from exc

        try:
            return AgentDecision(**data)

        except ValidationError as exc:
            raise AgentPlanningError(
                "The LLM returned an incomplete agent decision."
            ) from exc

    async def run(
        self,
        message: str,
    ) -> dict:
        try:
            decision = await run_in_threadpool(self._plan, message)
            decision = self._sanitize_decision(decision)
        except httpx.HTTPError:
            return {
                "answer": "The local model is unavailable. No CRM action was performed.",
                "decision": None,
                "tool_result": None,
                "error": {
                    "code": "model_unavailable",
                    "message": "Model request failed.",
                },
            }
        except AgentPlanningError as exc:
            return {
                "answer": (
                    "I couldn't understand how to handle that request. Please try rephrasing it."
                ),
                "decision": None,
                "tool_result": None,
                "error": {
                    "code": "planning_error",
                    "message": str(exc),
                },
            }

        if decision.action == "final":
            if not decision.answer:
                return {
                    "answer": ("I couldn't generate a response for that request."),
                    "decision": decision.model_dump(),
                    "tool_result": None,
                    "error": {
                        "code": "missing_final_answer",
                        "message": (
                            "The LLM selected final action without providing an answer."
                        ),
                    },
                }

            return {
                "answer": decision.answer,
                "decision": decision.model_dump(),
                "tool_result": None,
                "error": None,
            }

        if not decision.tool_name:
            return {
                "answer": ("I couldn't determine which CRM tool should be used."),
                "decision": decision.model_dump(),
                "tool_result": None,
                "error": {
                    "code": "missing_tool_name",
                    "message": (
                        "The LLM selected tool action without providing a tool name."
                    ),
                },
            }

        tool_result = await self.tool_executor.execute(
            tool_name=decision.tool_name,
            arguments=decision.arguments,
        )
        try:
            answer = await run_in_threadpool(
                self._answer, user_message=message, tool_result=tool_result
            )
        except httpx.HTTPError:
            return {
                "answer": "The operation result is available below, but the model could not summarize it.",
                "decision": decision.model_dump(),
                "tool_result": tool_result,
                "error": {
                    "code": "summary_unavailable",
                    "message": "Check the operation result before retrying.",
                },
            }
        return {
            "answer": answer,
            "decision": decision.model_dump(),
            "tool_result": tool_result,
            "error": None,
        }

    def _answer(
        self,
        user_message: str,
        tool_result: dict,
    ) -> str:
        result_json = json.dumps(
            tool_result,
            ensure_ascii=False,
            default=str,
        )
        system_prompt = """
            You are a helpful CRM assistant.
            You will receive the result of a CRM tool execution.
            If "ok" is true:
            - Answer the user's question using ONLY the data field.
            - Do not invent information.
            - Do not change numbers.

            If "ok" is false:
            - Explain the error to the user clearly.
            - Do not invent CRM data.
            - Do not claim that an action succeeded.

            Always reply in the same language as the user.

            Keep the answer concise and useful.Important interpretation rules:
            - For search_opportunities results:
            - "count" means the number of records returned in the current page.
            - "total" means the total number of matching opportunity records.
            - "limit" is the maximum page size.
            - "offset" is the pagination offset.

            - NEVER interpret "total" from search_opportunities as money, revenue, deal value, or sum of close_value.
            - Do not calculate or claim a monetary total unless the tool result explicitly contains a monetary aggregation produced for that purpose.
            - If count is smaller than total, clearly tell the user that only part of the matching records is currently displayed.

            For prepare_lead_email:
            - Clearly state that the email has NOT been sent yet.
            - Clearly say it is waiting for human approval.
            - Show the recipient, subject, and body for review.
            - Never say "sent" when status is pending_approval.

            """

        return self.llm.chat(
            messages=[
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": (
                        f"User question:\n{user_message}\n\nCRM data:\n{result_json}"
                    ),
                },
            ]
        )

    # لما اطلب منه هات طلباتي فيسجل اسم ال sales_agent ف السيرش رقم ال id بتاعي بدل ما يبحث بالاسم ال
    def _sanitize_decision(
        self,
        decision: AgentDecision,
    ) -> AgentDecision:
        if decision.action == "tool" and decision.tool_name == "search_opportunities":
            sales_agent = decision.arguments.get("sales_agent")
            invalid_values = {
                f"user_id_{self.user_context.user_id}",
                str(self.user_context.user_id),
            }

            if self.user_context.employee_id is not None:
                invalid_values.update(
                    {
                        f"employee_id_{self.user_context.employee_id}",
                        str(self.user_context.employee_id),
                    }
                )

            if sales_agent in invalid_values:
                decision.arguments.pop(
                    "sales_agent",
                    None,
                )

        return decision
