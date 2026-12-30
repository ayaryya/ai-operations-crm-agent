from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.employee import EmployeeModel
from app.models.user import UserModel, UserRole
from app.repositories.user_repository import UserRepository
from app.security.auth_dependencies import get_current_user, require_permission
from app.security.passwords import PasswordHasher
from app.security.permissions import Permission, has_permission
from app.services.user_service import (
    UserConflictError,
    UserNotFoundError,
    UserService,
    UserValidationError,
)

router = APIRouter(
    tags=["Users"],
)


class CreateUserRequest(BaseModel):
    email: str = Field(
        min_length=3,
        max_length=255,
    )
    password: str = Field(
        min_length=1,
        max_length=500,
    )
    role: UserRole
    employee_id: int | None = Field(
        default=None,
        gt=0,
    )
    new_employee: str | None = Field(
        default=None,
        max_length=200,
        description="Adds an employee with this name and links the account to them.",
    )


class ActiveRequest(BaseModel):
    is_active: bool


class PasswordRequest(BaseModel):
    password: str = Field(
        min_length=1,
        max_length=500,
    )


def run_user_action(action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except UserNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc
    except UserValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc
    except UserConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc


def get_user_service(
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_permission(Permission.USER_MANAGE)),
) -> UserService:
    return UserService(
        UserRepository(db),
        PasswordHasher(),
        current_user,
    )


def serialize_user(
    user: UserModel,
    employee: str | None,
    current_user: UserModel,
) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role.value,
        "is_active": user.is_active,
        "employee_id": user.employee_id,
        "employee": employee,
        "is_me": user.id == current_user.id,
    }


@router.get("/users")
def list_users(
    service: UserService = Depends(get_user_service),
):
    rows = service.repository.list_with_employees()
    return {
        "total": len(rows),
        "items": [
            serialize_user(user, employee, service.current_user)
            for user, employee in rows
        ],
    }


@router.post(
    "/users",
    status_code=201,
)
def create_user(
    request: CreateUserRequest,
    service: UserService = Depends(get_user_service),
):
    user = run_user_action(
        service.create,
        email=request.email,
        password=request.password,
        role=request.role,
        employee_id=request.employee_id,
        new_employee=request.new_employee,
    )
    return {"id": user.id}


@router.post("/users/{user_id}/active")
def set_user_active(
    user_id: int,
    request: ActiveRequest,
    service: UserService = Depends(get_user_service),
):
    user = run_user_action(
        service.set_active,
        user_id,
        request.is_active,
    )
    return {"id": user.id, "is_active": user.is_active}


@router.post("/users/{user_id}/password")
def reset_user_password(
    user_id: int,
    request: PasswordRequest,
    service: UserService = Depends(get_user_service),
):
    return {
        "id": run_user_action(
            service.reset_password,
            user_id,
            request.password,
        ).id
    }


@router.get("/employees/all")
def list_all_employees(
    service: UserService = Depends(get_user_service),
):
    """Everyone, with the open work that somebody else must take over when they leave."""
    return {"items": service.list_employees()}


@router.post("/employees/{employee_id}/active")
def set_employee_active(
    employee_id: int,
    request: ActiveRequest,
    service: UserService = Depends(get_user_service),
):
    employee = run_user_action(
        service.set_employee_active,
        employee_id,
        request.is_active,
    )
    return {"id": employee.id, "is_active": employee.is_active}


@router.get("/employees")
def list_employees(
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    """Names for the "assign to" and "link to employee" lists."""
    if not (
        has_permission(
            current_user,
            Permission.LEAD_ASSIGN,
        )
        or has_permission(
            current_user,
            Permission.USER_MANAGE,
        )
    ):
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to perform this action.",
        )
    employees = db.scalars(
        select(EmployeeModel)
        .where(EmployeeModel.is_active.is_(True))
        .order_by(EmployeeModel.name)
    ).all()
    return {
        "total": len(employees),
        "items": [
            {"id": employee.id, "name": employee.name, "role": employee.role}
            for employee in employees
        ],
    }
