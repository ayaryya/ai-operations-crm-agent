import re
from datetime import datetime, timezone
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from app.models.appointment import AppointmentModel, AppointmentStatus
from app.models.employee import EmployeeModel
from app.models.lead import LeadModel
from app.repositories.lead_repository import LeadRepository
from app.models.user import UserModel, UserRole
from app.repositories.user_repository import UserRepository
from app.security.passwords import PasswordHasher

MIN_PASSWORD_LENGTH = 10


class UserNotFoundError(Exception):
    """Raised when the account does not exist."""


class UserValidationError(Exception):
    """Raised when account data is not acceptable."""


class UserConflictError(Exception):
    """Raised when the email or the employee already has an account."""


class UserService:
    """Accounts. The router allows only administrators here, except for change_own_password."""

    def __init__(
        self,
        repository: UserRepository,
        password_hasher: PasswordHasher,
        current_user: UserModel,
    ):
        self.repository = repository
        self.password_hasher = password_hasher
        self.current_user = current_user

    def _check_password(
        self,
        password: str,
        email: str,
    ) -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise UserValidationError(
                f"The password must have at least {MIN_PASSWORD_LENGTH} characters."
            )
        if password.strip().lower() == email or len(set(password)) < 4:
            raise UserValidationError("The password is too easy to guess.")

    def _check_employee(
        self,
        role: UserRole,
        employee_id: int | None,
        user_id: int | None,
    ) -> None:
        if employee_id is None:
            if role == UserRole.SALES_AGENT:
                raise UserValidationError(
                    "A sales agent account must be linked to an employee."
                )
            return
        employee = self.repository.db.get(EmployeeModel, employee_id)
        if employee is None or not employee.is_active:
            raise UserValidationError("Choose an active employee.")
        owner = self.repository.get_by_employee_id(employee_id)
        if owner is not None and owner.id != user_id:
            raise UserConflictError("This employee already has an account.")

    def create(
        self,
        *,
        email: str,
        password: str,
        role: UserRole,
        employee_id: int | None,
        new_employee: str | None = None,
    ) -> UserModel:
        email = email.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise UserValidationError("Enter a valid email address.")
        self._check_password(password, email)
        new_employee = " ".join((new_employee or "").split())
        if not new_employee:
            self._check_employee(role, employee_id, None)
        elif employee_id is not None:
            raise UserValidationError("Choose an employee or add a new one, not both.")
        if self.repository.get_by_email(email) is not None:
            raise UserConflictError("An account with this email already exists.")
        try:
            if new_employee:
                employee_id = self._add_employee(new_employee, role)
            return self.repository.create(
                email=email,
                password_hash=self.password_hasher.hash(password),
                role=role,
                employee_id=employee_id,
            )
        except IntegrityError as exc:
            self.repository.db.rollback()
            raise UserConflictError(
                "An account with this email already exists."
            ) from exc

    def _add_employee(
        self,
        name: str,
        role: UserRole,
    ) -> int:
        """In the same transaction as the account, so a failed account leaves no employee behind."""
        db = self.repository.db
        if (
            db.scalar(
                select(EmployeeModel.id).where(
                    func.lower(EmployeeModel.name) == name.lower()
                )
            )
            is not None
        ):
            raise UserConflictError(
                "An employee with this name already exists. Choose them from the list."
            )
        # Only "sales_agent" employees are given leads automatically.
        employee = EmployeeModel(
            name=name,
            role={
                UserRole.SALES_AGENT: "sales_agent",
                UserRole.EMPLOYEE: "employee",
            }.get(role, "manager"),
        )
        db.add(employee)
        db.flush()
        return employee.id

    def list_employees(
        self,
    ) -> list[dict]:
        db = self.repository.db
        leads = LeadRepository(db).count_active_assignments(
            set(
                db.scalars(
                    select(LeadModel.assigned_employee_id).where(
                        LeadModel.assigned_employee_id.is_not(None)
                    )
                )
            )
        )
        appointments = dict(
            db.execute(
                select(AppointmentModel.employee_id, func.count())
                .where(
                    AppointmentModel.status == AppointmentStatus.SCHEDULED,
                    AppointmentModel.scheduled_end > datetime.now(timezone.utc),
                    AppointmentModel.automation_archived_at.is_(None),
                )
                .group_by(AppointmentModel.employee_id)
            ).all()
        )
        rows = db.execute(
            select(EmployeeModel, UserModel.email)
            .outerjoin(UserModel, UserModel.employee_id == EmployeeModel.id)
            .order_by(EmployeeModel.is_active.desc(), EmployeeModel.name)
        ).all()
        return [
            {
                "id": employee.id,
                "name": employee.name,
                "role": employee.role,
                "regional_office": employee.regional_office,
                "is_active": employee.is_active,
                "account": email,
                "open_leads": leads.get(employee.id, 0),
                "upcoming_appointments": appointments.get(employee.id, 0),
            }
            for employee, email in rows
        ]

    def set_employee_active(
        self,
        employee_id: int,
        is_active: bool,
    ) -> EmployeeModel:
        """An inactive employee gets no new leads. Their existing work stays until a manager reassigns it."""
        employee = self.repository.db.get(EmployeeModel, employee_id)
        if employee is None:
            raise UserNotFoundError("Employee not found.")
        employee.is_active = is_active
        self.repository.db.commit()
        return employee

    def _get_other(
        self,
        user_id: int,
    ) -> UserModel:
        # Nobody can lock themselves out, so at least one active administrator always remains.
        if user_id == self.current_user.id:
            raise UserValidationError("You cannot do this to your own account.")
        user = self.repository.get_by_id(user_id)
        if user is None:
            raise UserNotFoundError("Account not found.")
        return user

    def set_active(
        self,
        user_id: int,
        is_active: bool,
    ) -> UserModel:
        user = self._get_other(user_id)
        user.is_active = is_active
        self.repository.db.commit()
        return user

    def reset_password(
        self,
        user_id: int,
        password: str,
    ) -> UserModel:
        user = self._get_other(user_id)
        self._check_password(password, user.email)
        user.password_hash = self.password_hasher.hash(password)
        self.repository.db.commit()
        return user

    def change_own_password(
        self,
        current_password: str,
        new_password: str,
    ) -> UserModel:
        user = self.current_user
        if not self.password_hasher.verify(
            current_password,
            user.password_hash,
        ):
            raise UserValidationError("The current password is wrong.")
        if current_password == new_password:
            raise UserValidationError(
                "Choose a password different from the current one."
            )
        self._check_password(new_password, user.email)
        user.password_hash = self.password_hasher.hash(new_password)
        self.repository.db.commit()
        return user
