from datetime import datetime, timezone
from types import SimpleNamespace
from starlette.concurrency import run_in_threadpool

from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError
from app.agent.record_lookup import match_names
from app.agent.tools.opportunity_tools import (
    get_opportunity_details,
    search_opportunities,
    update_opportunity_stage,
)
from app.agent.tools.safe_sql_executor import (
    SQLValidationError,
)
from app.agent.tools.sql_analytics_tool import (
    SQLAnalyticsTool,
    SQLGenerationError,
)
from app.services.opportunity_service import (
    OpportunityNotFoundError,
    OpportunityPermissionError,
    OpportunityService,
    OpportunityStageError,
)
from app.models.user import UserModel
from app.security.permissions import (
    Permission,
    has_permission,
)
from app.agent.tools.lead_tools import (
    list_leads,
    create_lead,
    disqualify_lead,
    mark_lead_contacted,
    qualify_lead,
    assign_lead,
    auto_assign_lead,
)
from app.services.lead_service import (
    DuplicateLeadError,
    InvalidLeadStatusTransitionError,
    LeadAccessDeniedError,
    LeadNotFoundError,
    LeadService,
    LeadValidationError,
    NoAvailableSalesAgentError,
    LeadAssignmentDeniedError,
    LeadAssigneeNotFoundError,
    LeadAssigneeAmbiguousError,
    InvalidLeadAssignmentError,
)
from app.agent.tools.lead_conversion_tools import (
    convert_lead_to_opportunity,
)
from app.services.lead_conversion_service import (
    LeadConversionAccountNotFoundError,
    LeadConversionError,
    LeadConversionPermissionError,
    LeadConversionProductNotFoundError,
    LeadConversionService,
)
from app.integrations.n8n.appointment_dispatch_service import (
    AppointmentAutomationService,
)
from app.agent.tools.appointment_tools import (
    cancel_appointment,
    schedule_appointment,
    update_appointment,
)
from app.services.appointment_service import (
    AppointmentConflictError,
    AppointmentLeadNotFoundError,
    AppointmentNotFoundError,
    AppointmentPermissionDeniedError,
    AppointmentService,
    AppointmentValidationError,
)
from app.agent.tools.email_tools import (
    prepare_lead_email,
)
from app.services.outbound_email_service import (
    EmailApprovalError,
    EmailNotFoundError,
    EmailPermissionDeniedError,
    EmailValidationError,
    OutboundEmailService,
)
from app.integrations.n8n.notification_service import (
    NotificationAutomationService,
)
from app.models.appointment import AppointmentStatus
from app.agent.tools.appointment_tools import (
    _serialize_appointment,
    list_appointments,
    check_employee_availability,
    complete_appointment,
    mark_no_show,
)


class CRMToolNotFoundError(Exception):
    """Raised when the requested CRM tool does not exist."""


class ToolPermissionDeniedError(Exception):
    """Raised when a user cannot execute a CRM tool."""


class CRMToolExecutor:
    TOOL_PERMISSIONS = {
        "get_opportunity_details": (Permission.OPPORTUNITY_READ),
        "search_opportunities": (Permission.OPPORTUNITY_READ),
        "update_opportunity_stage": Permission.OPPORTUNITY_UPDATE,
        "analyze_crm": (Permission.ANALYTICS_READ),
        "list_leads": Permission.LEAD_READ,
        "create_lead": Permission.LEAD_CREATE,
        "mark_lead_contacted": (Permission.LEAD_UPDATE),
        "qualify_lead": (Permission.LEAD_UPDATE),
        "disqualify_lead": (Permission.LEAD_UPDATE),
        "assign_lead": (Permission.LEAD_ASSIGN),
        "auto_assign_lead": (Permission.LEAD_ASSIGN),
        "schedule_appointment": (Permission.APPOINTMENT_CREATE),
        "prepare_lead_email": (Permission.EMAIL_PREPARE),
        "convert_lead_to_opportunity": (Permission.LEAD_CONVERT),
        "update_appointment": (Permission.APPOINTMENT_UPDATE),
        "cancel_appointment": (Permission.APPOINTMENT_UPDATE),
        "list_appointments": Permission.APPOINTMENT_READ,
        "check_employee_availability": Permission.APPOINTMENT_READ,
        "complete_appointment": Permission.APPOINTMENT_UPDATE,
        "mark_no_show": Permission.APPOINTMENT_UPDATE,
    }

    def __init__(
        self,
        opportunity_service: OpportunityService,
        lead_service: LeadService,
        appointment_service: AppointmentService,
        lead_conversion_service: LeadConversionService,
        automation_service: (AppointmentAutomationService | None),
        sql_analytics_tool: SQLAnalyticsTool,
        current_user: UserModel,
        email_service: OutboundEmailService,
        notification_service: NotificationAutomationService | None = None,
        lead_repository=None,
    ):

        self.opportunity_service = opportunity_service
        self.lead_service = lead_service
        self.appointment_service = appointment_service
        self.lead_conversion_service = lead_conversion_service
        self.sql_analytics_tool = sql_analytics_tool
        self.current_user = current_user
        self.automation_service = automation_service
        self.email_service = email_service
        self.notification_service = notification_service
        self.lead_repository = lead_repository

    def _check_permission(
        self,
        tool_name: str,
    ) -> None:
        required_permission = self.TOOL_PERMISSIONS.get(tool_name)
        if required_permission is None:
            raise CRMToolNotFoundError(f"Unknown CRM tool: {tool_name}")

        if not has_permission(
            self.current_user,
            required_permission,
        ):
            raise ToolPermissionDeniedError(
                f"You do not have permission to use the tool '{tool_name}'."
            )

    def _add_lead_names(
        self,
        result: dict,
    ) -> dict:
        """People think of an appointment by its client. The name is added only for leads this user may open."""
        items = []
        for item in result["items"]:
            lead = (
                self.lead_repository.get_by_id(item["lead_id"])
                if self.lead_repository is not None
                else None
            )
            named = (
                {"lead_name": lead.full_name}
                if lead is not None and self.lead_service._can_modify_lead(lead)
                else {}
            )
            items.append({"appointment_id": item["appointment_id"], **named, **item})
        return {**result, "items": items}

    def find_leads(
        self,
        text: str,
        leave_out: str = "",
    ) -> tuple[list, bool]:
        return match_names(text, self.lead_service.list_names(), leave_out)

    def find_employees(
        self,
        text: str,
        everyone: bool = False,
    ) -> tuple[list, bool]:
        """Employees the text gives, in either alphabet: active sales agents, or everyone. Also whether it gives the whole name."""
        employees = self.lead_service.employee_repository
        return match_names(
            text,
            [
                SimpleNamespace(id=employee.id, full_name=employee.name)
                for employee in (
                    employees.list_everyone()
                    if everyone
                    else employees.list_active_sales_agents()
                )
            ],
        )

    def lead_by_id(
        self,
        lead_id: int,
    ):
        """None when the lead does not exist or this user may not open it."""
        return next(
            (row for row in self.lead_service.list_names() if row.id == lead_id), None
        )

    def appointments_of(
        self,
        lead_ids: list[int],
        past: bool,
    ) -> list[dict]:
        """Open appointments of these leads: those that have started, or those still to come."""
        now = datetime.now(timezone.utc)
        found = []
        for lead_id in lead_ids:
            try:
                rows = self.appointment_service.list_appointments(
                    lead_id=lead_id,
                    status=AppointmentStatus.SCHEDULED,
                    limit=100,
                    include_archived=False,
                )
            except AppointmentPermissionDeniedError:
                return []
            found += self._add_lead_names(
                {"items": [_serialize_appointment(row) for row in rows]}
            )["items"]
        return [
            item
            for item in found
            if (datetime.fromisoformat(str(item["scheduled_start"])) <= now) == past
        ]

    async def execute(
        self,
        tool_name: str,
        arguments: dict,
    ) -> dict:
        try:
            self._check_permission(tool_name)

            if tool_name == "search_opportunities":
                result = search_opportunities(
                    service=self.opportunity_service,
                    **arguments,
                )

            elif tool_name == "get_opportunity_details":
                result = get_opportunity_details(
                    service=self.opportunity_service,
                    **arguments,
                )

            elif tool_name == "update_opportunity_stage":
                result = update_opportunity_stage(
                    service=self.opportunity_service,
                    **arguments,
                )

            elif tool_name == "analyze_crm":
                try:
                    result = await run_in_threadpool(
                        self.sql_analytics_tool.run, **arguments
                    )
                except DBAPIError:
                    # The database message can echo SQL and schema details, so it is not returned.
                    return {
                        "ok": False,
                        "error": {
                            "code": "sql_execution_error",
                            "message": "The analytics query could not be run. Try rephrasing the question.",
                        },
                    }

            elif tool_name == "list_leads":
                result = list_leads(
                    service=self.lead_service,
                    **arguments,
                )

            elif tool_name == "create_lead":
                result = create_lead(
                    service=self.lead_service,
                    **arguments,
                )

            elif tool_name == "mark_lead_contacted":
                result = mark_lead_contacted(
                    service=self.lead_service,
                    **arguments,
                )

            elif tool_name == "qualify_lead":
                result = qualify_lead(
                    service=self.lead_service,
                    **arguments,
                )

            elif tool_name == "disqualify_lead":
                result = disqualify_lead(
                    service=self.lead_service,
                    **arguments,
                )

            elif tool_name == "assign_lead":
                result = await assign_lead(
                    service=self.lead_service,
                    notification_service=self.notification_service,
                    **arguments,
                )

            elif tool_name == "auto_assign_lead":
                result = auto_assign_lead(
                    service=self.lead_service,
                    **arguments,
                )

            elif tool_name == "schedule_appointment":
                result = await schedule_appointment(
                    service=self.appointment_service,
                    automation_service=(self.automation_service),
                    **arguments,
                    notification_service=self.notification_service,
                    lead_repository=self.lead_repository,
                )

            elif tool_name == "convert_lead_to_opportunity":
                result = convert_lead_to_opportunity(
                    service=self.lead_conversion_service,
                    **arguments,
                )

            elif tool_name == "update_appointment":
                result = await update_appointment(
                    service=self.appointment_service,
                    automation_service=(self.automation_service),
                    **arguments,
                )

            elif tool_name == "cancel_appointment":
                result = await cancel_appointment(
                    service=self.appointment_service,
                    automation_service=(self.automation_service),
                    **arguments,
                    notification_service=self.notification_service,
                    lead_repository=self.lead_repository,
                )

            elif tool_name == "prepare_lead_email":
                result = prepare_lead_email(
                    service=self.email_service,
                    **arguments,
                )

            elif tool_name == "list_appointments":
                result = self._add_lead_names(
                    list_appointments(
                        service=self.appointment_service,
                        **arguments,
                    )
                )

            elif tool_name == "check_employee_availability":
                result = check_employee_availability(
                    service=self.appointment_service,
                    employee_repository=self.lead_service.employee_repository,
                    **arguments,
                )

            elif tool_name == "complete_appointment":
                result = complete_appointment(
                    service=self.appointment_service,
                    **arguments,
                )

            elif tool_name == "mark_no_show":
                result = mark_no_show(
                    service=self.appointment_service,
                    **arguments,
                )

            else:
                raise CRMToolNotFoundError(f"Unknown CRM tool: {tool_name}")

            return {
                "ok": True,
                "data": result,
            }

        except OpportunityNotFoundError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "opportunity_not_found",
                    "message": str(exc),
                },
            }

        except (
            OpportunityPermissionError,
            OpportunityStageError,
        ) as exc:
            return {
                "ok": False,
                "error": {
                    "code": "opportunity_not_changed",
                    "message": str(exc),
                },
            }

        except ValidationError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_tool_arguments",
                    "message": str(exc),
                },
            }

        except ValueError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_value",
                    "message": str(exc),
                },
            }

        except TypeError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_tool_arguments",
                    "message": str(exc),
                },
            }

        except CRMToolNotFoundError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "tool_not_found",
                    "message": str(exc),
                },
            }

        except SQLGenerationError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "sql_generation_error",
                    "message": str(exc),
                },
            }

        except SQLValidationError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "unsafe_sql",
                    "message": str(exc),
                },
            }

        except ToolPermissionDeniedError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "permission_denied",
                    "message": str(exc),
                },
            }

        except DuplicateLeadError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "duplicate_lead",
                    "message": str(exc),
                },
            }

        except LeadValidationError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_lead",
                    "message": str(exc),
                },
            }

        except LeadNotFoundError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "lead_not_found",
                    "message": str(exc),
                },
            }

        except LeadAccessDeniedError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "lead_access_denied",
                    "message": str(exc),
                },
            }

        except InvalidLeadStatusTransitionError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_lead_status_transition",
                    "message": str(exc),
                },
            }

        except LeadAssignmentDeniedError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "lead_assignment_denied",
                    "message": str(exc),
                },
            }

        except LeadAssigneeNotFoundError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "lead_assignee_not_found",
                    "message": str(exc),
                },
            }

        except LeadAssigneeAmbiguousError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "lead_assignee_ambiguous",
                    "message": str(exc),
                },
            }

        except InvalidLeadAssignmentError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_lead_assignment",
                    "message": str(exc),
                },
            }

        except NoAvailableSalesAgentError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "no_available_sales_agent",
                    "message": str(exc),
                },
            }

        except AppointmentConflictError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "appointment_conflict",
                    "message": str(exc),
                },
            }

        except AppointmentLeadNotFoundError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "appointment_lead_not_found",
                    "message": str(exc),
                },
            }

        except AppointmentPermissionDeniedError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "appointment_permission_denied",
                    "message": str(exc),
                },
            }

        except AppointmentValidationError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_appointment",
                    "message": str(exc),
                },
            }

        except LeadConversionPermissionError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "lead_conversion_permission_denied",
                    "message": str(exc),
                },
            }

        except LeadConversionProductNotFoundError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "conversion_product_not_found",
                    "message": str(exc),
                },
            }

        except LeadConversionAccountNotFoundError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "conversion_account_not_found",
                    "message": str(exc),
                },
            }

        except LeadConversionError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "lead_conversion_error",
                    "message": str(exc),
                },
            }

        except AppointmentNotFoundError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "appointment_not_found",
                    "message": str(exc),
                },
            }

        except EmailPermissionDeniedError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "email_permission_denied",
                    "message": str(exc),
                },
            }

        except EmailValidationError as exc:
            return {
                "ok": False,
                "error": {
                    "code": "invalid_email_action",
                    "message": str(exc),
                },
            }
