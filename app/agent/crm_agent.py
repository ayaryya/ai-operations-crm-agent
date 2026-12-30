import json
import os
import re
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
from app.agent.memory import (
    CHANGE_LABELS,
    RECORD_MARK,
    ConversationTurn,
    changes_nothing,
    choice_text,
    confirmation_text,
    describe_records,
    hide_old_time,
    intended_action,
    names_a_record,
    needs_confirmation,
    nothing_changed,
    record_for,
    resolve_message,
    unclear_text,
    describe_for_planner,
    is_arabic,
)
from app.agent.record_lookup import (
    APPOINTMENT_TOOLS,
    LEAD_TOOLS,
    MAX_CHOICES,
    PAST_APPOINTMENT_TOOLS,
    bare_numbers,
    lead_record,
    not_found_text,
    only_of,
    picked_choice,
    which_employee_text,
    written_ids,
)
from datetime import (
    datetime,
    timedelta,
)
from zoneinfo import ZoneInfo

APP_TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "UTC"))

# Words or 24-hour times showing that an early hour such as 02:00 is intended.
EARLY_HOUR_PATTERN = re.compile(
    r"\ba\.?m\b|morning|night|midnight|dawn|صباح|الصبح|فجر|ليل|\b0\d:\d\d",
    re.IGNORECASE,
)

PEOPLE_WORDS = re.compile(
    r"عميل|عملاء|زبون|زباين|ليدز|\b(?:leads?|clients?|customers?)\b",
    re.IGNORECASE,
)
DEAL_WORDS = re.compile(
    r"صفق|فرص|\b(?:deals?|opportunit(?:y|ies))\b",
    re.IGNORECASE,
)
CONVERTED_WORDS = re.compile(
    r"[اإ]?تحول|حولنا|\bconverted\b",
    re.IGNORECASE,
)
STAGE_WORDS = re.compile(
    r"\b(?:won|win|wins|lost|lose|prospect\w*|engag\w*|open|closed?)\b|كسب|ربح|خسر|ناجح|محتمل|مفتوح|جاري|شغال|مقفول|اتقفل|مغلق",
    re.IGNORECASE,
)

EMPLOYEE_WORD = r"(?:assigned\s+)?(?:employees?|sales\s?(?:agents?|persons?|people|reps?)|agents?|owners?)\b"
# "Leads without an employee", "العملاء اللي مالهمش موظف". Arabic vowel marks are removed first.
NO_EMPLOYEE_WORDS = re.compile(
    "|".join(
        (
            r"\bunassigned\b",
            r"\bnot\s+(?:yet\s+)?(?:been\s+)?assigned\b",
            r"n[o']t\s+(?:yet\s+)?been\s+assigned\b",
            r"\b(?:nobody|no\s?one)\s+(?:is\s+)?(?:assigned|responsible)",
            rf"\b(?:no|without(?:\s+(?:an|any|a))?|lack(?:ing)?(?:\s+an?)?|n[o']t\s+have\s+(?:an|any))\s+{EMPLOYEE_WORD}",
            r"(?:من\s+غير|بدون|بلا|(?:ما|م)(?:ل|عند)(?:هم|ه|و|ها)ش|(?:ما|م)فيش|ليس\s+(?:له|لها|لهم|لديهم))\s+(?:ليهم\s+|لهم\s+|عليهم\s+)?(?:[أا]ي\s+|حد\s+)?(?:موظف|مندوب|مس[ؤئ]ول)",
            r"(?:مش|غير|لسه)\s+(?:متعين|معين|متوزع|موزع)",
            r"(?:ما|م)\s?ات(?:عين|وزع)\w*ش",
        )
    ),
    re.IGNORECASE,
)

# How the user words each status of a lead. The model often adds one that nobody asked for.
LEAD_STATUS_WORDS = {
    "new": r"\bnew\b|جديد|جداد|جدد",
    "contacted": r"\bcontacted\b|كلمناهم|اتكلمنا|(?:ات|ت)واصل",
    "qualified": r"(?<!dis)\bqualified\b|(?<!غير )(?<!مش )(?:ال)?مؤهل|اتأهل",
    "disqualified": r"disqualif|استبعد|مستبعد",
    "converted": r"\bconverted\b|[اإ]?تحول|حولنا",
}
PEOPLE_PLURAL = re.compile(
    r"عملاء|زباين|ليدز|\b(?:leads|clients|customers)\b",
    re.IGNORECASE,
)
OWNER_WORDS = re.compile(
    r"بتوع|بتاع|تبع|عند|(?<!\w)مع(?!\w)|متعين|معين|مس[ؤئ]ول|موظف|مندوب|['’]s\b|\bassigned to\b|\bhandled\b|\bbelong|\bowned\b|\bemployee\b|\bagent\b|\bwith\b|\bdo(?:es)?\b.*\bhave\b",
    re.IGNORECASE,
)
EMPLOYEE_NUMBER = re.compile(
    r"(?:employee|agent|موظف|مندوب)\s*(?:رقم|#|number|no\.?|id)?\s*(\d+)",
    re.IGNORECASE,
)

LOOK_UP_WORDS = re.compile(
    r"\b(?:find|search|look\s?up|details of|info(?:rmation)? (?:on|about))\b|\bدور(?:لي|ي)?\b|[اأ]بحث|بيانات|معلومات|تفاصيل",
    re.IGNORECASE,
)
VISIT_STATUS_WORDS = re.compile(
    r"complet|done|finish|cancel|no.?show|schedul|upcoming|خلص|تمت?\b|مكتمل|ملغ|[اإ]تلغ|ماحضر|ماجاش|جاي|قادم",
    re.IGNORECASE,
)

ARABIC_WEEKDAYS = (
    "الاثنين",
    "الثلاثاء",
    "الأربعاء",
    "الخميس",
    "الجمعة",
    "السبت",
    "الأحد",
)


def to_local_times(value):
    """Tools return UTC. The model repeats the hour it sees, so give it the application's local time."""
    if isinstance(value, dict):
        return {key: to_local_times(item) for key, item in value.items()}
    if isinstance(
        value,
        (
            list,
            tuple,
        ),
    ):
        return [to_local_times(item) for item in value]
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d\S*", value):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
        if value.tzinfo is None:
            return value.isoformat()
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone(APP_TIMEZONE).strftime("%Y-%m-%d %H:%M")
    return value


class AgentPlanningError(Exception):
    """Raised when the LLM returns an invalid tool decision."""


class AgentDecision(BaseModel):
    action: Literal["tool", "final"]
    tool_name: str | None = None
    arguments: dict = Field(
        default_factory=dict,
    )
    answer: str | None = None


class Target(BaseModel):
    """The record a change is about, or the reply that asks for it."""

    record: str | None = (
        None  # Found by name, so the user must see it before anything changes.
    )
    choices: list[str] = Field(
        default_factory=list,
    )
    missing: str | None = None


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

        15. list_appointments
        Use this when the user wants to see or list appointments.

        Arguments (all optional):
        - employee_id
        - lead_id
        - status: scheduled, completed, cancelled or no_show
        - start_from
        - end_before
        - limit
        - offset

        start_from and end_before must be ISO 8601 datetime strings with an explicit timezone offset.
        For "my appointments", set employee_id to the authenticated user's employee_id. Omit it if that is null.
        For a day such as "tomorrow", always set both start_from (00:00 that day) and end_before (00:00 the next day).

        16. check_employee_availability
        Use this when the user asks whether an employee is free during a time range.

        Arguments:
        - employee_name (when the user gives a name, exactly as written)
        - employee_id (only when the user gives a number)
        - scheduled_start
        - scheduled_end

        Never turn a name into an employee_id. If no end time is given, use one hour.

        17. complete_appointment
        Use this when the user says a specific appointment took place.

        Arguments:
        - appointment_id

        18. mark_no_show
        Use this when the user says the lead did not attend a specific appointment.

        Arguments:
        - appointment_id

        Never invent an appointment_id.

        19. list_leads
        Use this when the user wants to see, list, find or search leads (clients, عملاء, ليدز), or asks for the number of a lead by name.

        Arguments (all optional):
        - status: new, contacted, qualified, disqualified or converted
        - search: a name, company, email or phone
        - limit
        - offset

        Leads are people we may sell to. Deals and opportunities are different: use search_opportunities for them.

        20. update_opportunity_stage
        Use this when the user says a specific deal was won, lost, reopened or moved to Engaging.

        Arguments:
        - external_id
        - deal_stage: Engaging, Won or Lost
        - close_value (only for Won: the amount the user gives)

        Never invent an external_id or a close_value. If a won deal has no amount, use action "final" and ask for it.

        MISSING IDS AND TIMES
        - If an action needs a lead_id or appointment_id that the user did not give, use action "final" and ask for the number.
        - If the user gives an hour from 1 to 7 without saying morning or evening, it means the afternoon (13:00 to 19:00).

        TOOL SELECTION RULES

        If the user asks about ONE opportunity ID:
        use get_opportunity_details.

        If the user wants actual opportunity records (deals, صفقات):
        use search_opportunities. Set deal_stage only when the user names a stage; "my deals" has no stage.

        If the user wants people (عميل, عملاء, clients, leads), even by company or "converted to a deal":
        use list_leads.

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
        سجل Lead جديد اسمه Ahmed Mohamed،إيميله lead@example.test وشركته ABC.

        Response:
        {"action": "tool","tool_name": "create_lead","arguments": {"full_name": "Ahmed Mohamed","email": "lead@example.test","company_name": "ABC","source": "manual"},"answer": null}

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
        منى فاضية يوم 11 أكتوبر الساعة 4؟

        Response:
        {"action": "tool","tool_name": "check_employee_availability","arguments": {"employee_name": "منى","scheduled_start": "2026-10-11T16:00:00+03:00","scheduled_end": "2026-10-11T17:00:00+03:00"},"answer": null}

        User:
        ألغي الميعاد.

        Response:
        {"action": "final","tool_name": null,"arguments": {},"answer": "ممكن رقم الميعاد؟"}

        User:
        وريني العملاء المؤهلين

        Response:
        {"action": "tool","tool_name": "list_leads","arguments": {"status": "qualified"},"answer": null}

        User:
        كسبنا الصفقة EC4QE1BX بـ 5000

        Response:
        {"action": "tool","tool_name": "update_opportunity_stage","arguments": {"external_id": "EC4QE1BX","deal_stage": "Won","close_value": 5000},"answer": null}

        User:
        جهز إيميل لـ Lead رقم 4  أكدله ميعاد بكرة الساعة 3.

        Response:
        {"action": "tool","tool_name": "prepare_lead_email","arguments": {"lead_id": 4,"subject": "Appointment Confirmation","body": "Hello Yara, this is to confirm..."},"answer": null}

        """

        now = datetime.now(APP_TIMEZONE)
        time_context = (
            f"Current local datetime: {now.isoformat()}\n"
            f"Application timezone: {APP_TIMEZONE.key}\n"
            "Use these dates; do not calculate them yourself:\n"
            + "\n".join(
                f"- {label}: {day:%A} {ARABIC_WEEKDAYS[day.weekday()]} {day:%Y-%m-%d}"
                for label, day in [
                    ("today, النهارده, اليوم", now),
                    ("tomorrow, بكرة, غدا", now + timedelta(days=1)),
                    ("day after tomorrow, بعد بكرة, بعد غد", now + timedelta(days=2)),
                ]
                + [
                    (f"in {days} days", now + timedelta(days=days))
                    for days in range(3, 8)
                ]
            )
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
                    "content": self._resolve_arabic_days(message, now),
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
        history: list[ConversationTurn] | None = None,
        confirmed: AgentDecision | None = None,
    ) -> dict:
        """One message. Follow-ups are completed from the history, and changes that rest on it wait for a yes."""
        history = history or []
        extra = {
            "resolved_message": None,
            "confirmation": None,
            "references": None,
        }
        if confirmed is not None:
            return {**extra, **await self._execute(confirmed, message)}
        try:
            resolved = picked_choice(message, history) or (
                await run_in_threadpool(resolve_message, self.llm, message, history)
                if history
                else None
            )
        except httpx.HTTPError:
            return {
                **extra,
                "answer": "The local model is unavailable. No CRM action was performed.",
                "decision": None,
                "tool_result": None,
                "error": {
                    "code": "model_unavailable",
                    "message": "Model request failed.",
                },
            }
        if resolved is not None and resolved.choices:
            choices = "\n".join(
                f"{number}) {choice}"
                for number, choice in enumerate(resolved.choices, start=1)
            )
            return {
                **extra,
                "answer": choice_text(resolved.choices, message),
                "decision": None,
                "tool_result": None,
                "error": None,
                "references": choices,
            }
        extra["resolved_message"] = resolved.text if resolved else None
        return {
            **extra,
            **await self._run_request(message, extra["resolved_message"], history),
        }

    def _decide(
        self,
        message: str,
    ) -> AgentDecision:
        decision = self._sanitize_decision(self._plan(message), message)
        if (
            decision.tool_name == "update_appointment"
            and f"scheduled_start={to_local_times(decision.arguments).get('scheduled_start')},"
            in message
        ):
            # The model copied the time the appointment already has; ask again without showing it.
            message = hide_old_time(message)
            decision = self._sanitize_decision(self._plan(message), message)
        return decision

    def _record_was_not_needed(
        self,
        decision: AgentDecision,
        original: str,
    ) -> bool:
        """ "Is Sara free at 2?" gives its own numbers; an attached record would only replace them with its own."""
        return (
            decision.action == "tool"
            and decision.tool_name not in CHANGE_LABELS
            and re.search(r"\d", original) is not None
            and not any(
                decision.arguments.get(key)
                for key in (
                    "appointment_id",
                    "lead_id",
                    "external_id",
                )
            )
        )

    def _rescue(
        self,
        decision: AgentDecision,
        message: str,
        original: str,
    ) -> tuple[AgentDecision, bool]:
        """The planner talked about a known record instead of acting, sometimes claiming that it had acted."""
        action, arguments = intended_action(self.llm, message)
        if arguments is not None:
            return AgentDecision(
                action="tool", tool_name=action, arguments=arguments
            ), True
        if action == "question":
            return AgentDecision(
                action="final", answer=nothing_changed(decision.answer or "", original)
            ), False
        if action != "unclear":
            retry = self._decide(f"{message}\n(Use the tool {action}.)")
            if retry.action == "tool" and retry.tool_name == action:
                return retry, True
        return AgentDecision(action="final", answer=unclear_text(original)), False

    def _name_employee(
        self,
        decision: AgentDecision,
        text: str,
    ) -> bool:
        """Gives an assignment the employee's name as it is saved. True when the user wrote it another way and must see it."""
        given = str(decision.arguments.get("employee_name") or "")
        found = [
            row.full_name
            for row in self.tool_executor.find_employees(given)[0]
            or self.tool_executor.find_employees(text)[0]
        ]
        if len(found) != 1 or found[0].casefold() == given.casefold():
            return False
        decision.arguments["employee_name"] = found[0]
        return found[0].casefold() not in text.casefold()

    def _find_target(
        self,
        decision: AgentDecision,
        message: str,
        original: str,
    ) -> Target:
        """Puts the right id into the decision. The model's own id is kept only when the user wrote it."""
        tool, arguments = decision.tool_name, decision.arguments
        if tool in APPOINTMENT_TOOLS:
            key = "appointment_id"
        elif tool in LEAD_TOOLS or (
            tool == "list_appointments" and arguments.get("lead_id")
        ):
            key = "lead_id"
        elif tool == "list_appointments":
            # The model may leave the client out, and then answer for everybody.
            rows, whole = self.tool_executor.find_leads(message.split(RECORD_MARK)[0])
            if whole and len(rows) == 1:
                decision.arguments = {
                    name: value
                    for name, value in arguments.items()
                    if name
                    in (
                        "start_from",
                        "end_before",
                    )
                    or (name == "status" and VISIT_STATUS_WORDS.search(message))
                }
                decision.arguments["lead_id"] = rows[0].id
            return Target()
        else:
            return Target()
        arabic, text = is_arabic(original), message.split(RECORD_MARK)[0]
        written = written_ids(key, original)
        named, whole = (
            ([], False)
            if written
            else self.tool_executor.find_leads(
                text,
                leave_out=str(arguments.get("employee_name") or "")
                if tool == "assign_lead"
                else "",
            )
        )
        if not written:
            # A record from the conversation counts, unless this message gives someone else's whole name.
            shown = written_ids("lead_id", message)
            written = (
                set()
                if whole and shown and not shown & {row.id for row in named}
                else written_ids(key, message)
            )
        if written:
            if len(written) == 1:
                arguments[key] = next(iter(written))
                return Target()
            return (
                Target()
                if str(arguments.get(key)) in map(str, written)
                else Target(missing=not_found_text(key, arabic))
            )

        given = {
            number
            for number in bare_numbers(text)
            if str(number) == str(arguments.get(key))
        }
        if key == "lead_id":
            if given and not named:
                return Target()
            rows = named + [
                row
                for number in given
                if number not in {row.id for row in named}
                and (row := self.tool_executor.lead_by_id(number))
            ]
            records = [lead_record(row) for row in rows]
        else:
            lead_ids = list(written_ids("lead_id", text)) or [row.id for row in named]
            if given and not lead_ids:
                return Target()
            items = self.tool_executor.appointments_of(
                lead_ids[:MAX_CHOICES], past=tool in PAST_APPOINTMENT_TOOLS
            )
            records = [
                describe_records(
                    "list_appointments", {"ok": True, "data": {"items": [item]}}
                ).split(") ", 1)[1]
                for item in to_local_times(items)
            ]
            if lead_ids and not records:
                return Target(
                    missing=not_found_text(
                        "no_appointment",
                        arabic,
                        " / ".join(row.full_name for row in named[:3])
                        or f"#{lead_ids[0]}",
                    )
                )
        if not records:
            return Target(missing=not_found_text(key, arabic))
        if len(records) > 1:
            return Target(choices=records[:MAX_CHOICES])
        arguments[key] = int(re.search(rf"{key}=(\d+)", records[0]).group(1))
        return Target(record=records[0])

    def _plan_with_named_lead(
        self,
        message: str,
        original: str,
    ) -> tuple[AgentDecision, str, bool] | None:
        """The planner asked for a number although the message gives a name. Look it up and let it try again."""
        rows, _ = self.tool_executor.find_leads(message)
        if rows and LOOK_UP_WORDS.search(message):
            shared = [
                word
                for word in rows[0].full_name.split()
                if all(word in row.full_name.split() for row in rows)
            ]
            return (
                (
                    AgentDecision(
                        action="tool",
                        tool_name="list_leads",
                        arguments={"search": " ".join(shared)},
                    ),
                    message,
                    False,
                )
                if shared
                else None
            )
        if len(rows) > 1:
            action, _ = intended_action(self.llm, message)
            return (
                (AgentDecision(action="tool", tool_name=action), message, True)
                if action in LEAD_TOOLS | APPOINTMENT_TOOLS
                else None
            )
        if not rows:
            return None
        message = f"{message}{RECORD_MARK}{describe_for_planner(lead_record(rows[0]))}]"
        decision = self._decide(message)
        if decision.action == "final":
            decision, _ = self._rescue(decision, message, original)
        return decision, message, True

    async def _run_request(
        self,
        original: str,
        resolved: str | None,
        history: list[ConversationTurn],
    ) -> dict:
        message = resolved or original
        rescued = False
        try:
            decision = await run_in_threadpool(self._decide, message)
            if (
                resolved
                and RECORD_MARK in resolved
                and self._record_was_not_needed(decision, original)
            ):
                message, resolved = original, None
                decision = await run_in_threadpool(self._decide, message)
            if decision.action == "final" and names_a_record(message):
                decision, rescued = await run_in_threadpool(
                    self._rescue, decision, message, original
                )
            elif decision.action == "final":
                again = await run_in_threadpool(
                    self._plan_with_named_lead, message, original
                )
                if again:
                    decision, message, rescued = again
            target, renamed = Target(), False
            if decision.action == "tool" and decision.tool_name:
                if decision.tool_name == "assign_lead":
                    renamed = await run_in_threadpool(
                        self._name_employee, decision, message.split(RECORD_MARK)[0]
                    )
                target = await run_in_threadpool(
                    self._of_employee, decision, message.split(RECORD_MARK)[0]
                )
                if not target.missing:
                    target = await run_in_threadpool(
                        self._find_target, decision, message, original
                    )
                if target.record and decision.tool_name == "update_appointment":
                    # Now that the appointment is known, its day and length can complete "move it to 4".
                    known = f"{message.split(RECORD_MARK)[0]}{RECORD_MARK}{describe_for_planner(target.record)}]"
                    moved = await run_in_threadpool(self._decide, known)
                    if moved.tool_name == decision.tool_name:
                        moved.arguments["appointment_id"] = decision.arguments[
                            "appointment_id"
                        ]
                        decision = moved
                    elif not decision.arguments.get("scheduled_start"):
                        decision = AgentDecision(
                            action="final", answer=unclear_text(original)
                        )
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

        if target.missing:
            return {
                "answer": target.missing,
                "decision": None,
                "tool_result": None,
                "error": None,
            }
        if target.choices:
            return {
                "answer": choice_text(target.choices, original),
                "decision": None,
                "tool_result": None,
                "error": None,
                "references": "\n".join(
                    f"{number}) {choice}"
                    for number, choice in enumerate(target.choices, start=1)
                ),
            }

        if renamed or needs_confirmation(
            decision.tool_name,
            decision.arguments,
            original,
            message if rescued or target.record else resolved,
        ):
            record = target.record or record_for(decision.arguments, history)
            if (
                not record
                and decision.arguments.get("lead_id")
                and (
                    lead := self.tool_executor.lead_by_id(decision.arguments["lead_id"])
                )
            ):
                record = lead_record(lead)
            if changes_nothing(
                decision.tool_name, to_local_times(decision.arguments), record
            ):
                return {
                    "answer": unclear_text(original),
                    "decision": decision.model_dump(),
                    "tool_result": None,
                    "error": None,
                }
            return {
                "answer": confirmation_text(
                    decision.tool_name,
                    to_local_times(decision.arguments),
                    message,
                    history,
                    record,
                ),
                "decision": decision.model_dump(),
                "tool_result": None,
                "error": None,
                "confirmation": {
                    "tool_name": decision.tool_name,
                    "arguments": decision.arguments,
                },
                # Kept so that "no, make it 6" still knows which record this was about.
                "references": f"1) {record}" if record else None,
            }

        return await self._execute(decision, message)

    async def _execute(
        self,
        decision: AgentDecision,
        message: str,
    ) -> dict:
        tool_result = await self.tool_executor.execute(
            tool_name=decision.tool_name,
            arguments=decision.arguments,
        )
        references = describe_records(decision.tool_name, to_local_times(tool_result))
        try:
            answer = await run_in_threadpool(
                self._answer,
                user_message=message.split(RECORD_MARK)[0],
                tool_result=tool_result,
            )
        except httpx.HTTPError:
            return {
                "answer": "The operation result is available below, but the model could not summarize it.",
                "decision": decision.model_dump(),
                "tool_result": tool_result,
                "references": references,
                "error": {
                    "code": "summary_unavailable",
                    "message": "Check the operation result before retrying.",
                },
            }
        return {
            "answer": answer,
            "decision": decision.model_dump(),
            "tool_result": tool_result,
            "references": references,
            "error": None,
        }

    def _answer(
        self,
        user_message: str,
        tool_result: dict,
    ) -> str:
        result_json = json.dumps(
            to_local_times(tool_result),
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

        data = tool_result.get("data")
        rows = (
            data
            if isinstance(data, list)
            else next(
                (
                    data[key]
                    for key in (
                        "items",
                        "rows",
                    )
                    if isinstance(data.get(key), list)
                ),
                [],
            )
            if isinstance(data, dict)
            else []
        )
        table_note = (
            (
                f"The user already sees all {len(rows)} rows in a table under your answer. Do not list the rows. "
                "Answer in at most three sentences.\n\n"
            )
            if len(rows) > 5
            else ""
        )
        # An Arabic question with an English name in it was once answered in Russian.
        language_note = (
            "Write the whole answer in Arabic. Keep names and emails exactly as they are in the data.\n\n"
            if is_arabic(user_message)
            else ""
        )
        return self.llm.chat(
            messages=[
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": (
                        f"User question:\n{user_message}\n\n{table_note}{language_note}"
                        f"CRM data:\n{result_json}"
                    ),
                },
            ]
        )

    # لما اطلب منه هات طلباتي فيسجل اسم ال sales_agent ف السيرش رقم ال id بتاعي بدل ما يبحث بالاسم ال
    def _keep_to_the_words_used(
        self,
        decision: AgentDecision,
        words: str,
    ) -> None:
        """The model mixes up people with deals, and adds "Won" to "my deals", which would silently hide the rest."""
        converted = CONVERTED_WORDS.search(words) is not None
        if PEOPLE_WORDS.search(words) and (converted or not DEAL_WORDS.search(words)):
            search = decision.arguments.get("account")
            decision.tool_name = "list_leads"
            decision.arguments = {
                key: value
                for key, value in (
                    ("status", "converted" if converted else None),
                    ("search", search),
                )
                if value
            }
        elif not STAGE_WORDS.search(words):
            decision.arguments.pop("deal_stage", None)

    def _kept_filters(
        self,
        decision: AgentDecision,
        words: str,
    ) -> dict:
        """Paging from the model, and the status only when the user's own words give one."""
        kept = {
            key: decision.arguments[key]
            for key in (
                "limit",
                "offset",
            )
            if decision.tool_name == "list_leads" and decision.arguments.get(key)
        }
        written = [
            status
            for status, pattern in LEAD_STATUS_WORDS.items()
            if re.search(pattern, words, re.IGNORECASE)
        ]
        return {**kept, "status": written[0]} if len(written) == 1 else kept

    def _of_employee(
        self,
        decision: AgentDecision,
        text: str,
    ) -> Target:
        """ "Priya's leads" and "Priya's appointments": the model has no reliable way to say whose, and may answer for someone else."""
        text = re.sub(r"[\u064b-\u0652\u0640]", "", text)
        arguments, search = (
            decision.arguments,
            str(decision.arguments.get("search") or ""),
        )
        listing = decision.tool_name == "list_leads"
        leads = listing or (
            decision.tool_name
            in (
                "search_opportunities",
                "analyze_crm",
            )
            and PEOPLE_WORDS.search(text)
            and not DEAL_WORDS.search(text)
            and not STAGE_WORDS.search(text)
        )
        if arguments.get("unassigned") or not (
            leads or decision.tool_name == "list_appointments"
        ):
            return Target()
        rows, whole = self.tool_executor.find_employees(text, everyone=True)
        clients, client = self.tool_executor.find_leads(text)
        if leads:
            owned = OWNER_WORDS.search(text) or PEOPLE_PLURAL.search(text)
            meant = (
                rows
                and owned
                and (whole or not client)
                and (
                    whole
                    or not any(
                        self._names_a_company(search, row.full_name) for row in rows
                    )
                )
            )
        else:
            meant = rows and not client and (whole or not clients)
        if not meant:
            if listing:
                self._drop_unknown_employee(decision, text)
            return Target()
        if len(rows) > 1:
            return Target(
                missing=which_employee_text(
                    [row.full_name for row in rows], is_arabic(text)
                )
            )
        if leads:
            kept = self._kept_filters(decision, text)
            if (
                listing
                and search
                and search.lower() in text.lower()
                and not only_of(search, rows[0].full_name)
            ):
                kept["search"] = search
            decision.tool_name, decision.arguments = (
                "list_leads",
                {**kept, "employee_name": rows[0].full_name},
            )
        else:
            decision.arguments = {
                key: value
                for key, value in arguments.items()
                if value
                and (
                    key
                    in (
                        "start_from",
                        "end_before",
                    )
                    or (key == "status" and VISIT_STATUS_WORDS.search(text))
                )
            }
            decision.arguments["employee_id"] = rows[0].id
        return Target()

    def _names_a_company(
        self,
        search: str,
        employee: str,
    ) -> bool:
        """ "Stone Bakery" only shares a word with the employee Grace Stone."""
        return len({only_of(word, employee) for word in search.split()}) == 2

    def _drop_unknown_employee(
        self,
        decision: AgentDecision,
        text: str,
    ) -> None:
        """No known employee is named. Keep a number or name the user wrote, so that the tool can say it was not found."""
        given = [
            decision.arguments.pop(key, None)
            for key in (
                "employee_name",
                "sales_agent",
                "assigned_employee",
                "assigned_to",
                "employee",
                "owner",
            )
        ]
        written = next(
            (str(name) for name in given if name and str(name).lower() in text.lower()),
            None,
        )
        number = str(decision.arguments.pop("employee_id", None))
        if written:
            decision.arguments["employee_name"] = written
        elif number in EMPLOYEE_NUMBER.findall(text):
            decision.arguments["employee_id"] = int(number)
        if str(decision.arguments.get("status") or "").lower() not in {
            "",
            *LEAD_STATUS_WORDS,
        }:
            decision.arguments.pop("status")

    def _only_without_employee(
        self,
        decision: AgentDecision,
        words: str,
    ) -> None:
        """The planner has no word for this filter: it makes up an argument, or asks the deals instead."""
        words = re.sub(r"[\u064b-\u0652\u0640]", "", words)
        listing = decision.tool_name == "list_leads"
        if not NO_EMPLOYEE_WORDS.search(words) or not (
            listing
            or (
                decision.tool_name
                in (
                    "search_opportunities",
                    "analyze_crm",
                )
                and PEOPLE_WORDS.search(words)
                and not DEAL_WORDS.search(words)
            )
        ):
            return
        search = str(decision.arguments.get("search") or "")
        kept = self._kept_filters(decision, words)
        if (
            search
            and search.lower() in words.lower()
            and not re.search(
                rf"{EMPLOYEE_WORD}|assigned|موظف|مندوب|مس[ؤئ]ول", search, re.IGNORECASE
            )
        ):
            kept["search"] = search
        decision.tool_name, decision.arguments = (
            "list_leads",
            {**kept, "unassigned": True},
        )

    def _resolve_arabic_days(
        self,
        message: str,
        now: datetime,
    ) -> str:
        # The model reads "بعد بكرة" (day after tomorrow) as "بكرة" (tomorrow), so give it dates.
        after_tomorrow = f"يوم {now + timedelta(days=2):%Y-%m-%d}"
        tomorrow = f"يوم {now + timedelta(days=1):%Y-%m-%d}"
        # A joined letter ("لبكرة", "وبكرة") stays in front of the date.
        message = re.sub(
            r"\b([لو]?)بعد\s+(?:بكر[ةه]|غد[اًا]*)(?!\w)",
            rf"\g<1>{after_tomorrow}",
            message,
        )
        return re.sub(
            r"\b([لو]?)بكر[ةه]\b",
            rf"\g<1>{tomorrow}",
            message,
        )

    def _move_early_hours_to_afternoon(
        self,
        arguments: dict,
        message: str | None,
    ) -> None:
        # "Tomorrow at 2" means 14:00 for an appointment unless the user says otherwise.
        try:
            start = datetime.fromisoformat(arguments["scheduled_start"])
            end = datetime.fromisoformat(arguments["scheduled_end"])
        except (
            KeyError,
            TypeError,
            ValueError,
        ):
            return
        if (
            message
            and 1 <= start.hour <= 6
            and not EARLY_HOUR_PATTERN.search(message.split(RECORD_MARK)[0])
        ):
            arguments["scheduled_start"] = (start + timedelta(hours=12)).isoformat()
            if end.date() == start.date() and end.hour < 12:
                arguments["scheduled_end"] = (end + timedelta(hours=12)).isoformat()

    def _sanitize_decision(
        self,
        decision: AgentDecision,
        message: str | None = None,
    ) -> AgentDecision:
        if decision.action == "tool":
            # The model sometimes drops the offset; such times are in the application timezone.
            for key in (
                "scheduled_start",
                "scheduled_end",
                "start_from",
                "end_before",
            ):
                value = decision.arguments.get(key)
                try:
                    parsed = datetime.fromisoformat(value)
                except (
                    TypeError,
                    ValueError,
                ):
                    continue
                if parsed.tzinfo is None:
                    decision.arguments[key] = parsed.replace(
                        tzinfo=APP_TIMEZONE
                    ).isoformat()

            self._move_early_hours_to_afternoon(decision.arguments, message)

            # Use the user's own words: the model can corrupt text while copying it.
            if decision.tool_name == "analyze_crm" and message:
                decision.arguments = {"question": message}

        if decision.action == "tool" and decision.tool_name == "list_leads":
            # The model sometimes names the field it searches; the tool has one search for all of them.
            for key in (
                "company_name",
                "full_name",
                "name",
                "email",
                "phone",
                "account",
            ):
                value = decision.arguments.pop(key, None)
                if value and not decision.arguments.get("search"):
                    decision.arguments["search"] = value

        if (
            decision.action == "tool"
            and decision.tool_name == "search_opportunities"
            and message
        ):
            self._keep_to_the_words_used(decision, message.split(RECORD_MARK)[0])

        if decision.action == "tool" and message:
            self._only_without_employee(decision, message.split(RECORD_MARK)[0])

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
