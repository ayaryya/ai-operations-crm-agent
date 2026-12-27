import re
from app.models.lead import (
    LeadModel,
    LeadSource,
    LeadStatus,
)
from app.models.user import (
    UserModel,
    UserRole,
)
from app.repositories.lead_repository import (
    LeadRepository,
)
from app.repositories.employee_repository import (
    EmployeeRepository,
)
from app.security.permissions import (
    Permission,
    has_permission,
)


class DuplicateLeadError(Exception):
    """Raised when a lead already exists."""


class LeadValidationError(Exception):
    """Raised when lead data is invalid."""


class LeadNotFoundError(Exception):
    """Raised when a lead cannot be found."""


class InvalidLeadStatusTransitionError(Exception):
    """Raised when a lead status transition is not allowed."""


class LeadAccessDeniedError(Exception):
    """Raised when a user cannot modify a lead."""


class LeadAssignmentDeniedError(Exception):
    """Raised when a user cannot assign leads."""


class LeadAssigneeNotFoundError(Exception):
    """Raised when the target employee cannot be found."""


class LeadAssigneeAmbiguousError(Exception):
    """Raised when more than one employee matches."""


class InvalidLeadAssignmentError(Exception):
    """Raised when a lead cannot currently be assigned."""


class NoAvailableSalesAgentError(Exception):
    """Raised when no active sales agent is available."""


class LeadService:
    ALLOWED_STATUS_TRANSITIONS = {
        LeadStatus.NEW: {
            LeadStatus.CONTACTED,
        },
        LeadStatus.CONTACTED: {
            LeadStatus.QUALIFIED,
            LeadStatus.DISQUALIFIED,
        },
        LeadStatus.QUALIFIED: set(),
        LeadStatus.DISQUALIFIED: set(),
        LeadStatus.CONVERTED: set(),
    }

    def __init__(
        self,
        repository: LeadRepository,
        employee_repository: EmployeeRepository,
        current_user: UserModel,
    ):
        self.repository = repository
        self.employee_repository = employee_repository
        self.current_user = current_user

    def _normalize_email(
        self,
        email: str | None,
    ) -> str | None:
        if email is None:
            return None

        email = email.strip().lower()

        if not email:
            return None

        return email

    def _normalize_phone(
        self,
        phone: str | None,
    ) -> str | None:
        if phone is None:
            return None

        phone = phone.strip()
        if not phone:
            return None

        normalized = re.sub(
            r"[^\d+]",
            "",
            phone,
        )
        if not normalized:
            return None

        return normalized

    def _normalize_optional_text(
        self,
        value: str | None,
    ) -> str | None:
        if value is None:
            return None

        value = value.strip()
        return value or None

    def create_lead(
        self,
        *,
        full_name: str,
        email: str | None = None,
        phone: str | None = None,
        company_name: str | None = None,
        source: LeadSource = LeadSource.MANUAL,
        notes: str | None = None,
    ) -> LeadModel:
        full_name = full_name.strip()
        if not full_name:
            raise LeadValidationError("Lead name cannot be empty.")

        email = self._normalize_email(email)
        phone = self._normalize_phone(phone)
        company_name = self._normalize_optional_text(company_name)
        notes = self._normalize_optional_text(notes)

        if email is None and phone is None:
            raise LeadValidationError("A lead must have an email or phone number.")

        duplicate = self.repository.find_duplicate(
            email=email,
            phone=phone,
        )
        if duplicate is not None:
            raise DuplicateLeadError("A lead with this email or phone already exists.")

        return self.repository.create(
            full_name=full_name,
            email=email,
            phone=phone,
            company_name=company_name,
            source=source,
            status=LeadStatus.NEW,
            assigned_employee_id=None,
            created_by_user_id=self.current_user.id,
            notes=notes,
        )

    # لو ادمن او سيلز مانجر او المستخدم الحالي هو المستخدم اللي ف الليد او اسم العامل هو اسم العامل الحالي اللي ف الليد
    def _can_modify_lead(
        self,
        lead: LeadModel,
    ) -> bool:
        if self.current_user.role in {
            UserRole.ADMIN,
            UserRole.SALES_MANAGER,
        }:
            return True

        if self.current_user.role == UserRole.SALES_AGENT:
            created_by_user = lead.created_by_user_id == self.current_user.id
            assigned_to_employee = (
                self.current_user.employee_id is not None
                and lead.assigned_employee_id == self.current_user.employee_id
            )
            return created_by_user or assigned_to_employee

        return False

    def change_status(
        self,
        *,
        lead_id: int,
        new_status: LeadStatus,
    ) -> LeadModel:
        lead = self.repository.get_by_id(lead_id)
        if lead is None:
            raise LeadNotFoundError("Lead not found.")

        if not self._can_modify_lead(lead):
            raise LeadAccessDeniedError("You do not have access to this lead.")

        current_status = lead.status
        allowed_statuses = self.ALLOWED_STATUS_TRANSITIONS.get(
            current_status,
            set(),
        )
        if new_status not in allowed_statuses:
            raise InvalidLeadStatusTransitionError(
                f"Cannot change lead status from '{current_status.value}' to '{new_status.value}'."
            )

        return self.repository.update_status(
            lead=lead,
            status=new_status,
        )

    # بيختار الموظف يدويا ويكتب رقم الموظف
    def assign_lead(
        self,
        *,
        lead_id: int,
        employee_name: str,
    ) -> LeadModel:
        if not has_permission(
            self.current_user,
            Permission.LEAD_ASSIGN,
        ):
            raise LeadAssignmentDeniedError(
                "You do not have permission to assign leads."
            )

        lead = self.repository.get_by_id(lead_id)
        if lead is None:
            raise LeadNotFoundError("Lead not found.")

        if lead.status != LeadStatus.QUALIFIED:
            raise InvalidLeadAssignmentError("Only qualified leads can be assigned.")

        employee_name = employee_name.strip()
        if not employee_name:
            raise LeadValidationError("Employee name cannot be empty.")

        employees = self.employee_repository.find_by_name(employee_name)
        if not employees:
            raise LeadAssigneeNotFoundError("Employee not found.")

        if len(employees) > 1:
            raise LeadAssigneeAmbiguousError(
                "More than one employee matches this name."
            )

        employee = employees[0]
        if not employee.is_active:
            raise InvalidLeadAssignmentError(
                "Cannot assign a lead to an inactive employee."
            )

        return self.repository.assign_employee(
            lead=lead,
            employee_id=employee.id,
        )

    # نخلي LeadService تختار أقل موظف عليه شغل وتعينه اتوماتيكي
    def auto_assign_lead(
        self,
        *,
        lead_id: int,
    ) -> LeadModel:
        if not has_permission(
            self.current_user,
            Permission.LEAD_ASSIGN,
        ):
            raise LeadAssignmentDeniedError(
                "You do not have permission to assign leads."
            )

        lead = self.repository.get_by_id(lead_id)
        if lead is None:
            raise LeadNotFoundError("Lead not found.")

        if lead.status != LeadStatus.QUALIFIED:
            raise InvalidLeadAssignmentError("Only qualified leads can be assigned.")

        if lead.assigned_employee_id is not None:
            raise InvalidLeadAssignmentError("Lead is already assigned.")

        sales_agents = self.employee_repository.list_active_sales_agents()
        if not sales_agents:
            raise NoAvailableSalesAgentError("No active sales agent is available.")

        employee_ids = {employee.id for employee in sales_agents}
        workloads = self.repository.count_active_assignments(employee_ids)
        selected_employee = min(
            sales_agents,
            key=lambda employee: (
                workloads.get(
                    employee.id,
                    0,
                ),
                employee.id,
            ),
        )
        return self.repository.assign_employee(
            lead=lead,
            employee_id=selected_employee.id,
        )
