from sqlalchemy import func, or_, select, false
from sqlalchemy.orm import Session
from app.models.account import AccountModel
from app.models.employee import EmployeeModel
from app.models.opportunity import OpportunityModel
from app.models.product import ProductModel
from datetime import date


class OpportunityRepository:
    def __init__(self, db: Session, allowed_employee_ids: set[int] | None = None):
        self.db = db

    # Get opportunity with related CRM information
    def get_details_by_external_id(
        self,
        external_id: str,
        allowed_employee_ids: set[int] | None = None,
    ) -> dict | None:
        statement = (
            select(
                OpportunityModel.external_id.label("external_id"),
                EmployeeModel.name.label("sales_agent"),
                ProductModel.name.label("product"),
                AccountModel.name.label("account"),
                OpportunityModel.deal_stage.label("deal_stage"),
                OpportunityModel.engage_date.label("engage_date"),
                OpportunityModel.close_date.label("close_date"),
                OpportunityModel.close_value.label("close_value"),
            )
            .join(
                EmployeeModel,
                OpportunityModel.employee_id == EmployeeModel.id,
            )
            .join(
                ProductModel,
                OpportunityModel.product_id == ProductModel.id,
            )
            .outerjoin(
                AccountModel,
                OpportunityModel.account_id == AccountModel.id,
            )
            .where(OpportunityModel.external_id == external_id)
        )

        if allowed_employee_ids is not None:
            if not allowed_employee_ids:
                statement = statement.where(false())
            else:
                statement = statement.where(
                    OpportunityModel.employee_id.in_(allowed_employee_ids)
                )
        result = self.db.execute(statement).mappings().one_or_none()
        if result is None:
            return None
        return dict(result)

    def list_opportunities(
        self,
        deal_stage: str | None = None,
        product: str | None = None,
        sales_agent: str | None = None,
        account: str | None = None,
        search: str | None = None,
        limit: int = 20,
        offset: int = 0,
        allowed_employee_ids: set[int] | None = None,
    ) -> list[dict]:
        statement = (
            select(
                OpportunityModel.external_id.label("external_id"),
                EmployeeModel.name.label("sales_agent"),
                ProductModel.name.label("product"),
                AccountModel.name.label("account"),
                OpportunityModel.deal_stage.label("deal_stage"),
                OpportunityModel.engage_date.label("engage_date"),
                OpportunityModel.close_date.label("close_date"),
                OpportunityModel.close_value.label("close_value"),
            )
            .join(
                EmployeeModel,
                OpportunityModel.employee_id == EmployeeModel.id,
            )
            .join(
                ProductModel,
                OpportunityModel.product_id == ProductModel.id,
            )
            .outerjoin(
                AccountModel,
                OpportunityModel.account_id == AccountModel.id,
            )
        )

        if deal_stage is not None:
            statement = statement.where(OpportunityModel.deal_stage == deal_stage)
        if product is not None:
            statement = statement.where(ProductModel.name.ilike(f"%{product}%"))

        if sales_agent is not None:
            statement = statement.where(EmployeeModel.name.ilike(f"%{sales_agent}%"))

        if account is not None:
            statement = statement.where(AccountModel.name.ilike(f"%{account}%"))

        if search:
            statement = statement.where(self._matches(search))

        if allowed_employee_ids is not None:
            if not allowed_employee_ids:
                statement = statement.where(false())

            else:
                statement = statement.where(
                    OpportunityModel.employee_id.in_(allowed_employee_ids)
                )

        statement = (
            statement.order_by(OpportunityModel.id.desc()).limit(limit).offset(offset)
        )
        results = self.db.execute(statement).mappings().all()
        return [dict(result) for result in results]

    def count_opportunities(
        self,
        deal_stage: str | None = None,
        product: str | None = None,
        sales_agent: str | None = None,
        account: str | None = None,
        search: str | None = None,
        allowed_employee_ids: set[int] | None = None,
    ) -> int:
        statement = (
            select(func.count(OpportunityModel.id))
            .join(
                EmployeeModel,
                OpportunityModel.employee_id == EmployeeModel.id,
            )
            .join(
                ProductModel,
                OpportunityModel.product_id == ProductModel.id,
            )
            .outerjoin(
                AccountModel,
                OpportunityModel.account_id == AccountModel.id,
            )
        )

        if deal_stage is not None:
            statement = statement.where(OpportunityModel.deal_stage == deal_stage)

        if product is not None:
            statement = statement.where(ProductModel.name.ilike(f"%{product}%"))

        if sales_agent is not None:
            statement = statement.where(EmployeeModel.name.ilike(f"%{sales_agent}%"))

        if account is not None:
            statement = statement.where(AccountModel.name.ilike(f"%{account}%"))

        if search:
            statement = statement.where(self._matches(search))

        if allowed_employee_ids is not None:
            if not allowed_employee_ids:
                statement = statement.where(false())

            else:
                statement = statement.where(
                    OpportunityModel.employee_id.in_(allowed_employee_ids)
                )
        return self.db.scalar(statement) or 0

    @staticmethod
    def _matches(
        search: str,
    ):
        columns = (
            OpportunityModel.external_id,
            AccountModel.name,
            ProductModel.name,
            EmployeeModel.name,
        )
        return or_(*(column.icontains(search, autoescape=True) for column in columns))

    def get_for_update(
        self,
        external_id: str,
        allowed_employee_ids: set[int] | None = None,
    ) -> OpportunityModel | None:
        statement = select(OpportunityModel).where(
            OpportunityModel.external_id == external_id
        )
        if allowed_employee_ids is not None:
            statement = statement.where(
                OpportunityModel.employee_id.in_(allowed_employee_ids)
            )
        return self.db.scalar(
            statement.with_for_update().execution_options(populate_existing=True)
        )

    def create_from_lead(
        self,
        *,
        external_id: str,
        employee_id: int,
        product_id: int,
        account_id: int | None,
    ) -> OpportunityModel:
        opportunity = OpportunityModel(
            external_id=external_id,
            employee_id=employee_id,
            product_id=product_id,
            account_id=account_id,
            deal_stage="Prospecting",
            engage_date=date.today(),
            close_date=None,
            close_value=None,
        )

        self.db.add(opportunity)
        self.db.flush()
        return opportunity
