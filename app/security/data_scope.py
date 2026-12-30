from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.employee import EmployeeModel
from app.models.user import UserModel, UserRole


def get_opportunity_employee_scope(user: UserModel, db: Session) -> set[int] | None:
    if user.role == UserRole.ADMIN:
        return None
    if user.employee_id is None:
        return set()
    if user.role == UserRole.SALES_AGENT:
        return {user.employee_id}
    if user.role == UserRole.SALES_MANAGER:
        reports = select(EmployeeModel.id).where(
            EmployeeModel.manager_id == user.employee_id
        )
        return {user.employee_id, *db.scalars(reports)}
    return set()
