import re
from datetime import datetime, timezone
from app.config import automation_not_before, end_of_today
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
        LeadStatus.QUALIFIED: {
            LeadStatus.DISQUALIFIED,
        },
        LeadStatus.DISQUALIFIED: {
            LeadStatus.CONTACTED,
        },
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

        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise LeadValidationError("Enter a valid email address.")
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

    def update_details(
        self,
        *,
        lead_id: int,
        **changes,
    ) -> LeadModel:
        """Correct a lead's own data. Only the fields that are given change."""
        lead = self.repository.get_by_id(lead_id)
        if lead is None:
            raise LeadNotFoundError("Lead not found.")
        if not has_permission(
            self.current_user,
            Permission.LEAD_UPDATE,
        ) or not self._can_modify_lead(lead):
            raise LeadAccessDeniedError("You do not have access to this lead.")
        clean = {"email": self._normalize_email, "phone": self._normalize_phone}
        values = {
            key: clean.get(key, self._normalize_optional_text)(value)
            for key, value in changes.items()
        }
        if "full_name" in values and values["full_name"] is None:
            raise LeadValidationError("Lead name cannot be empty.")
        email, phone = values.get("email", lead.email), values.get("phone", lead.phone)
        if email is None and phone is None:
            raise LeadValidationError("A lead must have an email or phone number.")
        if (
            email is None
            and lead.email is not None
            and self.repository.has_waiting_drafts(lead.id)
        ):
            raise LeadValidationError(
                "An email to this lead is waiting for approval. Approve or reject it first."
            )
        # Compare only what changed, so an old duplicate does not block other corrections.
        if (
            self.repository.find_duplicate(
                email=email if email != lead.email else None,
                phone=phone if phone != lead.phone else None,
                other_than=lead.id,
            )
            is not None
        ):
            raise DuplicateLeadError("A lead with this email or phone already exists.")
        return self.repository.update_details(lead, values)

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

    def list_leads(
        self,
        *,
        status: LeadStatus | None = None,
        search: str | None = None,
        limit: int = 25,
        offset: int = 0,
        only: str | None = None,
        ids: list[int] | None = None,
        employee_ids: list[int] | None = None,
    ) -> tuple[list, int]:
        """The same leads this user may change: all of them for managers, their own for sales agents."""
        if not has_permission(
            self.current_user,
            Permission.LEAD_READ,
        ):
            raise LeadAccessDeniedError("You do not have permission to view leads.")
        everything = self.current_user.role in {
            UserRole.ADMIN,
            UserRole.SALES_MANAGER,
        }
        return self.repository.list_page(
            status=status,
            search=(search or "").strip() or None,
            only_user_id=None if everything else self.current_user.id,
            only_employee_id=None if everything else self.current_user.employee_id,
            limit=limit,
            offset=offset,
            only=only,
            due_before=end_of_today(),
            ids=ids,
            employee_ids=employee_ids,
        )

    def list_names(
        self,
    ) -> list:
        """The same leads as list_leads, for finding one by its name."""
        if not has_permission(
            self.current_user,
            Permission.LEAD_READ,
        ):
            return []
        everything = self.current_user.role in {
            UserRole.ADMIN,
            UserRole.SALES_MANAGER,
        }
        return self.repository.list_names(
            only_user_id=None if everything else self.current_user.id,
            only_employee_id=None if everything else self.current_user.employee_id,
        )

    def can_follow_up(
        self,
        lead: LeadModel,
    ) -> bool:
        """Whether the daily workflow would prepare a draft for this lead once it is due."""
        cutoff = automation_not_before()
        created_at = (
            lead.created_at
            if lead.created_at.tzinfo
            else lead.created_at.replace(tzinfo=timezone.utc)
        )
        return (
            bool(lead.email)
            and lead.status
            in {
                LeadStatus.NEW,
                LeadStatus.CONTACTED,
                LeadStatus.QUALIFIED,
            }
            and (cutoff is None or created_at >= cutoff)
        )

    def schedule_follow_up(
        self,
        *,
        lead_id: int,
        at: datetime | None,
    ) -> LeadModel:
        """Choose when the next draft is prepared. The draft still waits for approval before it is sent."""
        lead = self.repository.get_by_id(lead_id)
        if lead is None:
            raise LeadNotFoundError("Lead not found.")
        if not self._can_modify_lead(lead):
            raise LeadAccessDeniedError("You do not have access to this lead.")
        if at is not None:
            if not self.can_follow_up(lead):
                raise LeadValidationError(
                    "This lead cannot get automatic follow-ups: it needs an email address and must be an open, recent lead."
                )
            if at <= datetime.now(timezone.utc):
                raise LeadValidationError("The follow-up must be in the future.")
        return self.repository.set_next_follow_up(lead, at)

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
