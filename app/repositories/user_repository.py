from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.employee import EmployeeModel
from app.models.user import UserModel


class UserRepository:
    def __init__(
        self,
        db: Session,
    ):
        self.db = db

    def get_by_email(
        self,
        email: str,
    ) -> UserModel | None:
        statement = select(UserModel).where(UserModel.email == email)
        return self.db.scalar(statement)

    def get_by_id(
        self,
        user_id: int,
    ) -> UserModel | None:
        statement = select(UserModel).where(UserModel.id == user_id)
        return self.db.scalar(statement)

    def list_with_employees(
        self,
    ) -> list:
        return self.db.execute(
            select(UserModel, EmployeeModel.name)
            .outerjoin(EmployeeModel, EmployeeModel.id == UserModel.employee_id)
            .order_by(UserModel.id)
        ).all()

    def create(
        self,
        *,
        email: str,
        password_hash: str,
        role,
        employee_id: int | None = None,
        is_active: bool = True,
    ) -> UserModel:
        user = UserModel(
            email=email,
            password_hash=password_hash,
            role=role,
            employee_id=employee_id,
            is_active=is_active,
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)

        return user

    def get_by_employee_id(
        self,
        employee_id: int,
    ) -> UserModel | None:
        statement = select(UserModel).where(UserModel.employee_id == employee_id)
        return self.db.scalar(statement)
