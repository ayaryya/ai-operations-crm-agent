from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models.employee import EmployeeModel


class EmployeeRepository:
    def __init__(
        self,
        db: Session,
    ):
        self.db = db

    def find_by_name(
        self,
        name: str,
    ) -> list[EmployeeModel]:
        statement = select(EmployeeModel).where(EmployeeModel.name.ilike(name))
        return list(self.db.scalars(statement).all())

    def list_everyone(
        self,
    ) -> list[EmployeeModel]:
        """Including people who left: their leads may still be under their name."""
        return list(
            self.db.scalars(select(EmployeeModel).order_by(EmployeeModel.id)).all()
        )

    def list_active_sales_agents(
        self,
    ) -> list[EmployeeModel]:
        statement = (
            select(EmployeeModel)
            .where(
                EmployeeModel.role == "sales_agent",
                EmployeeModel.is_active.is_(True),
            )
            .order_by(EmployeeModel.id)
        )
        return list(self.db.scalars(statement).all())
